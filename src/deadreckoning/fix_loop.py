"""
FIX loop: injectable dispatcher + deterministic fixes for script-write-path gaps.

Convergence = dispatcher returns None (no more applicable fixes), not validate success.
All mutations on working copy only — original never touched.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Optional, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from .confidentiality import parse_yes_no
from .models import DependencyGraph, EnvSpec, Gap, GapKind, PackageSpec


# ---------------------------------------------------------------------------
# Fix actions
# ---------------------------------------------------------------------------


class FixAction(BaseModel):
    kind: str  # "install_package" | "rewrite_path" | "fix_write_path" | "add_missing_script_output"
    package_name: Optional[str] = None
    package_version: Optional[str] = None
    script: Optional[Path] = None
    old_path: Optional[str] = None
    new_path: Optional[str] = None
    exhibit_path: Optional[str] = None
    write_call: Optional[str] = None  # LLM-generated code snippet for add_missing_script_output


# ---------------------------------------------------------------------------
# Fix context
# ---------------------------------------------------------------------------


class FixContext(BaseModel):
    working_copy: Path
    graph: DependencyGraph
    env_spec: Optional[EnvSpec] = None
    iteration: int = 0
    applied_fixes: list[FixAction] = Field(default_factory=list)
    last_stderr: Optional[str] = None  # stderr from most recent script execution

    model_config = {"arbitrary_types_allowed": True}


# ---------------------------------------------------------------------------
# Dispatcher protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class Dispatcher(Protocol):
    def next_fix(self, gaps: list[Gap], context: FixContext) -> Optional[FixAction]: ...


# ---------------------------------------------------------------------------
# Fix tools (pure functions — mutate files on working_copy)
# ---------------------------------------------------------------------------


def _rewrite_quoted(text: str, old: str, new: str) -> tuple[str, int]:
    """Replace quoted old with quoted new; return (new_text, count)."""
    pattern = re.compile(r'(["\'])' + re.escape(old) + r'\1')
    count = len(pattern.findall(text))
    new_text = pattern.sub(lambda m: m.group(1) + new + m.group(1), text)
    return new_text, count


def _script_abs(working_copy: Path, script: Path) -> Path:
    if script.is_absolute():
        return script
    return working_copy / script


# Calls whose path argument is the output file itself. A quoted literal is
# only rewritten when it is a whole argument of one of these — an allowlist,
# so an unknown construct fails closed (gap left open) rather than open
# (working code rewritten). Matched against the full call name and its last
# dotted / `::` segment (`plt.savefig` -> `savefig`, `readr::write_csv`).
_WRITER_CALLS = frozenset({
    # R
    "ggsave", "pdf", "png", "svg", "jpeg", "tiff", "bmp", "cairo_pdf",
    "postscript", "write.csv", "write_csv", "write.table", "write_tsv",
    "write_delim", "saveRDS", "save", "sink", "writeLines", "write_lines",
    "stargazer", "kable", "modelsummary", "texreg", "screenreg", "htmlreg",
    # Python
    "savefig", "to_csv", "to_parquet", "to_latex", "to_excel", "open",
    # Julia
    "CSV.write",
    # MATLAB
    "saveas", "exportgraphics", "print", "writetable", "writematrix", "writecell",
})

# Characters that mean the literal is a template or holds an interpolated
# piece: Stata `$global` / `` `local' ``, Julia `$x`, glue/format `{x}`,
# sprintf / Python `%s`.
_TEMPLATE_CHARS_RE = re.compile(r"[$`{}%]")

# Stata writes are commands, not calls: the path follows the command word.
_STATA_WRITE_PREFIX_RE = re.compile(
    r"(?:graph\s+export|\busing|\bsave)\s*$", re.IGNORECASE
)


def _enclosing_call_name(text: str, pos: int) -> Optional[str]:
    """Name of the innermost call whose parentheses enclose `pos`, or None.
    Skips over quoted strings while scanning back so parens inside string
    literals don't count."""
    depth = 0
    i = pos - 1
    quote: Optional[str] = None
    while i >= 0:
        c = text[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == ")":
            depth += 1
        elif c == "(":
            if depth == 0:
                m = re.search(r"([A-Za-z_][\w.:]*)\s*$", text[:i])
                return m.group(1) if m else None
            depth -= 1
        i -= 1
    return None


def _is_writer_call(name: Optional[str]) -> bool:
    if not name:
        return False
    name = name.split("::")[-1]
    return name in _WRITER_CALLS or name.split(".")[-1] in _WRITER_CALLS


# Calls that assemble a path from pieces. A literal inside one is a fragment,
# never the full path. Used by the looser `require_writer=False` mode.
_PATH_BUILDER_CALLS = frozenset({
    "file.path", "here", "paste", "paste0", "sprintf", "glue", "str_glue",
    "format", "join", "Path", "PurePath", "joinpath", "fullfile", "string",
    "normpath", "abspath", "expanduser", "strcat", "fmt",
})


def _is_builder_call(name: Optional[str]) -> bool:
    if not name:
        return False
    name = name.split("::")[-1]
    return name in _PATH_BUILDER_CALLS or name.split(".")[-1] in _PATH_BUILDER_CALLS


def is_safe_literal_rewrite(
    text: str, old: str, stata: bool = False, require_writer: bool = True,
) -> bool:
    """True only if replacing every quoted `old` in `text` swaps a complete,
    literal path — not a fragment of a path assembled at runtime.

    Refuses (fail closed) when the literal is a template ($, `, {}, %), has a
    string prefix (f"", r"", raw""), is joined to anything by an operator or
    juxtaposition (`OUT + "x"`, `OUT * "x"`, `[d 'x']`, `"%s" % d`), or sits
    inside a path builder (file.path, joinpath, fullfile, os.path.join,
    sprintf, paste0, Path, ...).

    `require_writer=True` (output paths, `fix_write_path`): stricter
    allowlist — every occurrence must be a whole argument of a known writer
    call (or, for Stata, follow `graph export` / `using` / `save`).
    `require_writer=False` (`rewrite_path`, which also targets reads and
    plain assignments like `root <- "/Users/..."`): only the template /
    prefix / operator / builder refusals apply."""
    if _TEMPLATE_CHARS_RE.search(old):
        return False
    pattern = re.compile(r'(["\'])' + re.escape(old) + r"\1")
    writer_hit = False
    found = False
    for m in pattern.finditer(text):
        found = True
        if m.start() > 0 and (text[m.start() - 1].isalnum() or text[m.start() - 1] == "_"):
            return False  # string prefix: f"...", r"...", raw"..."
        pre = text[: m.start()].rstrip()
        post = text[m.end():].lstrip()
        if not require_writer:
            if _is_builder_call(_enclosing_call_name(text, m.start())):
                return False
            if (pre and pre[-1] in "+*/%") or (post and post[0] in "+*/%"):
                return False
            if not stata and pre and (pre[-1].isalnum() or pre[-1] in "_])'\""):
                return False  # juxtaposition: MATLAB [d 'x'], Julia d"x"
            continue
        if stata:
            rest = text[m.end():].lstrip(" \t")
            if _STATA_WRITE_PREFIX_RE.search(pre) and (not rest or rest[0] in ",\r\n"):
                writer_hit = True
                continue
            return False
        if not pre or pre[-1] not in "(,=" or pre.endswith(("==", "!=", "<=", ">=")):
            return False
        if not post or post[0] not in ",)":
            return False
        if _is_writer_call(_enclosing_call_name(text, m.start())):
            writer_hit = True
        else:
            return False
    return writer_hit if require_writer else found


def is_runtime_built_write(gap: Gap, graph: DependencyGraph) -> bool:
    """True for a `script_writes_wrong_path` gap whose captured write path is
    not a plain literal write argument — i.e. the script may well already
    write the right file via a path built at runtime. Such a gap is for the
    author to check, not for any dispatcher (deterministic or LLM) to fix."""
    if gap.kind != GapKind.script_writes_wrong_path or gap.exhibit is None:
        return False
    rec = next((e for e in graph.exhibits if e.tex_path == gap.exhibit and e.source), None)
    if rec is None:
        return False
    script = rec.source.script
    if not script.is_absolute():
        script = graph.project_root / script
    try:
        text = script.read_text(errors="replace")
    except OSError:
        return False
    return not is_safe_literal_rewrite(
        text, str(rec.source.written_path), stata=script.suffix.lower() == ".do",
    )


def fix_write_path(working_copy: Path, action: FixAction) -> bool:
    """Correct output path in a script write call.

    Refuses — returns False, file untouched — unless the old path is a
    complete literal argument of a known write call (see
    `is_safe_literal_rewrite`). A path built at runtime
    (`file.path(outdir, "fig.pdf")`, `"$figs/fig.pdf"`, `f"{OUT}/fig.pdf"`)
    may already be correct; a literal replace inside it would break it."""
    if not action.script or not action.old_path or not action.new_path:
        return False
    path = _script_abs(working_copy, action.script)
    if not path.exists():
        return False
    text = path.read_text(errors="replace")
    if not is_safe_literal_rewrite(text, action.old_path, stata=path.suffix.lower() == ".do"):
        return False
    new_text, count = _rewrite_quoted(text, action.old_path, action.new_path)
    if not count:
        return False
    path.write_text(new_text)
    return True


def install_package(env_spec: Optional[EnvSpec], action: FixAction) -> bool:
    """Add package to env_spec (in-memory mutation)."""
    if env_spec is None or not action.package_name:
        return False
    if any(p.name == action.package_name for p in env_spec.packages):
        return True
    from .models import PinMethod
    env_spec.packages.append(PackageSpec(
        name=action.package_name,
        version=action.package_version,
        pin_method=PinMethod.unknown,
    ))
    return True


def rewrite_path(working_copy: Path, action: FixAction) -> bool:
    """Rewrite one quoted path string in a script. Refuses when the string
    is a fragment of a runtime-built path (see `is_safe_literal_rewrite`,
    `require_writer=False`)."""
    if not action.script or not action.old_path or not action.new_path:
        return False
    path = _script_abs(working_copy, action.script)
    if not path.exists():
        return False
    text = path.read_text(errors="replace")
    if not is_safe_literal_rewrite(
        text, action.old_path, stata=path.suffix.lower() == ".do", require_writer=False,
    ):
        return False
    new_text, count = _rewrite_quoted(text, action.old_path, action.new_path)
    if not count:
        return False
    path.write_text(new_text)
    return True


def add_missing_script_output(working_copy: Path, action: FixAction) -> bool:
    """Append LLM-generated write call to end of script file."""
    if not action.script or not action.write_call:
        return False
    path = _script_abs(working_copy, action.script)
    if not path.exists():
        return False
    existing = path.read_text(errors="replace")
    if action.write_call.strip() in existing:
        return False  # already present
    with path.open("a") as f:
        f.write("\n" + action.write_call.rstrip() + "\n")
    return True


def apply_fix(
    working_copy: Path,
    action: FixAction,
    env_spec: Optional[EnvSpec] = None,
) -> bool:
    dispatch = {
        "fix_write_path":            lambda: fix_write_path(working_copy, action),
        "install_package":           lambda: install_package(env_spec, action),
        "rewrite_path":              lambda: rewrite_path(working_copy, action),
        "add_missing_script_output": lambda: add_missing_script_output(working_copy, action),
    }
    fn = dispatch.get(action.kind)
    return fn() if fn else False


# ---------------------------------------------------------------------------
# Deterministic dispatcher
# ---------------------------------------------------------------------------


class DeterministicDispatcher:
    """
    Handles gaps fixable without LLM:
      - script_writes_wrong_path → fix_write_path
    """

    def __init__(self) -> None:
        self._handled: set[str] = set()

    def next_fix(self, gaps: list[Gap], context: FixContext) -> Optional[FixAction]:
        for gap in gaps:
            if gap.kind != GapKind.script_writes_wrong_path:
                continue
            if gap.exhibit is None:
                continue
            key = str(gap.exhibit)
            if key in self._handled:
                continue

            exhibit_rec = next(
                (e for e in context.graph.exhibits
                 if e.tex_path == gap.exhibit and e.source is not None),
                None,
            )
            if exhibit_rec is None:
                continue

            src = exhibit_rec.source
            try:
                script_rel = src.script.relative_to(context.working_copy)
            except ValueError:
                script_rel = src.script

            self._handled.add(key)
            return FixAction(
                kind="fix_write_path",
                script=script_rel,
                old_path=str(src.written_path),
                new_path=str(gap.exhibit),
            )

        return None  # converged


# ---------------------------------------------------------------------------
# Fix loop result
# ---------------------------------------------------------------------------


class FixLoopResult(BaseModel):
    iterations: int = 0
    fixes_applied: list[FixAction] = Field(default_factory=list)
    converged: bool = False
    final_gaps: list[Gap] = Field(default_factory=list)
    error: Optional[str] = None
    llm_reasoning: list[str] = Field(default_factory=list)
    # Proposed fixes that could not be applied safely (e.g. a path built at
    # runtime); their gaps stay open for the author.
    skipped_fixes: list[FixAction] = Field(default_factory=list)
    stopped_by_author: bool = False
    rejected_action: Optional[FixAction] = None


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def run_fix_loop(
    working_copy: Path,
    graph: DependencyGraph,
    env_spec: Optional[EnvSpec] = None,
    dispatcher: Optional[Dispatcher] = None,
    max_iterations: int = 10,
) -> tuple[FixLoopResult, DependencyGraph]:
    """
    Run FIX convergence loop. Returns (result, updated_graph).
    Mutates working_copy scripts only.

    `max_iterations` caps *applied* fixes. A fix that cannot be applied is
    recorded in `skipped_fixes` and the loop moves on to the next gap —
    one unfixable gap must not hide the fixable ones after it. Skips are
    capped separately (initial gap count + `max_iterations`; the default
    dispatcher proposes each gap at most once, so it never reaches this)
    so a custom dispatcher that keeps re-proposing an unappliable fix
    cannot spin forever.
    """
    from .graph import build_graph

    if dispatcher is None:
        dispatcher = DeterministicDispatcher()

    result = FixLoopResult()
    current_graph = graph
    iteration = 0
    max_skips = len(graph.gaps) + max_iterations

    while True:
        result.iterations = iteration + 1
        context = FixContext(
            working_copy=working_copy,
            graph=current_graph,
            env_spec=env_spec,
            iteration=iteration,
            applied_fixes=list(result.fixes_applied),
        )

        action = dispatcher.next_fix(current_graph.gaps, context)
        if action is None:
            result.converged = True
            break
        if len(result.fixes_applied) >= max_iterations:
            result.error = f"Did not converge after {max_iterations} applied fixes"
            break
        if len(result.skipped_fixes) >= max_skips:
            result.error = f"Gave up after {max_skips} fixes could not be applied"
            break

        if apply_fix(working_copy, action, env_spec):
            result.fixes_applied.append(action)
            current_graph = build_graph(working_copy)
        else:
            result.skipped_fixes.append(action)
        iteration += 1

    result.final_gaps = list(current_graph.gaps)
    return result, current_graph


# ---------------------------------------------------------------------------
# LLM fix loop — re-runs scripts to capture stderr for the dispatcher
# ---------------------------------------------------------------------------


def _default_approve_fn(action: FixAction) -> bool:
    """Interactive per-fix approval — see issue #28. `y`/`yes`/`true`/`1`
    applies and continues; anything else stops the loop without applying."""
    change = action.new_path or action.package_version or action.write_call or "—"
    print(f"\n[dr] proposed fix: {action.kind}  script={action.script or '—'}  -> {change}")
    raw = input("Apply this fix? [y/n]: ")
    return parse_yes_no(raw)


def run_llm_fix_loop(
    working_copy: Path,
    graph: DependencyGraph,
    env_spec: Optional[EnvSpec] = None,
    dispatcher: Optional[Dispatcher] = None,
    master_script: str = "code/run.R",
    max_iterations: Optional[int] = None,
    initial_stderr: Optional[str] = None,
    approve_fn: Optional[Callable[[FixAction], bool]] = None,
) -> tuple[FixLoopResult, DependencyGraph]:
    """
    Run FIX loop with actual script re-execution after each fix.
    Uses LLMDispatcher by default; falls back gracefully if no API key.
    `initial_stderr` should be the stderr from the run that triggered this loop —
    without it, iteration 0 has no gaps and no stderr, so the dispatcher never
    even sees the original failure.

    Each proposed fix is gated on `approve_fn` (default: interactive y/n
    prompt) — the author is the stopping condition, not `max_iterations`
    (unbounded by default; still overridable as a safety valve). `y`
    applies and continues; `n` stops immediately without applying that
    fix (`result.stopped_by_author`, `result.rejected_action`). See #28.

    Returns (result, updated_graph).
    """
    from .graph import build_graph
    from .runner import run_natively

    if dispatcher is None:
        from .llm_dispatcher import LLMDispatcher
        dispatcher = LLMDispatcher()
    if approve_fn is None:
        approve_fn = _default_approve_fn

    result = FixLoopResult()
    current_graph = graph
    last_stderr: Optional[str] = initial_stderr
    iteration = 0

    while True:
        result.iterations = iteration + 1
        context = FixContext(
            working_copy=working_copy,
            graph=current_graph,
            env_spec=env_spec,
            iteration=iteration,
            applied_fixes=list(result.fixes_applied),
            last_stderr=last_stderr,
        )

        action = dispatcher.next_fix(current_graph.gaps, context)
        if action is None:
            result.converged = True
            break

        if not approve_fn(action):
            result.stopped_by_author = True
            result.rejected_action = action
            break

        applied = apply_fix(working_copy, action, env_spec)
        if not applied:
            # Stop (the LLM dispatcher is unbounded and non-deterministic, so
            # no `continue` here) — but don't report an approved fix that
            # changed nothing as success.
            result.skipped_fixes.append(action)
            result.error = "Approved fix could not be applied (unsafe or no match); stopped"
            break

        result.fixes_applied.append(action)
        current_graph = build_graph(working_copy)

        run = run_natively(working_copy, master_script=master_script)
        last_stderr = run.stderr

        if hasattr(dispatcher, "reasoning") and dispatcher.reasoning:
            result.llm_reasoning.extend(dispatcher.reasoning)
            dispatcher.reasoning.clear()

        if run.success:
            result.converged = True
            break

        iteration += 1
        if max_iterations is not None and iteration >= max_iterations:
            result.error = f"Did not converge after {max_iterations} iterations"
            break

    result.final_gaps = list(current_graph.gaps)
    return result, current_graph


# ---------------------------------------------------------------------------
# AGENT_REPORT.md — append-only FIX section
# ---------------------------------------------------------------------------


def append_fix_report(working_copy: Path, fix_result: FixLoopResult) -> None:
    """Append FIX loop summary to AGENT_REPORT.md (creates file if absent)."""
    report = working_copy / "AGENT_REPORT.md"
    lines = [
        "\n## FIX loop\n",
        f"Iterations: {fix_result.iterations}  "
        f"| Converged: {'yes' if fix_result.converged else 'no'}  "
        f"| Fixes applied: {len(fix_result.fixes_applied)}\n",
    ]

    if fix_result.fixes_applied:
        lines.append("| # | Kind | Script | Old path | New path |")
        lines.append("|---|------|--------|----------|----------|")
        for i, fa in enumerate(fix_result.fixes_applied, 1):
            lines.append(
                f"| {i} | {fa.kind} | `{fa.script or '—'}` "
                f"| `{fa.old_path or '—'}` | `{fa.new_path or '—'}` |"
            )
    else:
        lines.append("_No fixes needed._")

    if fix_result.error:
        lines.append(f"\n**Warning:** {fix_result.error}")

    if fix_result.skipped_fixes:
        lines.append(
            f"\nNot applied ({len(fix_result.skipped_fixes)}) — the path is not a "
            "plain literal write argument (e.g. built at runtime from a variable "
            "or macro), so it was left for you to check:"
        )
        for fa in fix_result.skipped_fixes:
            lines.append(
                f"- `{fa.kind}` in `{fa.script or '—'}`: "
                f"`{fa.old_path or '—'}` → `{fa.new_path or '—'}`"
            )

    if fix_result.stopped_by_author:
        ra = fix_result.rejected_action
        rejected_desc = f"`{ra.kind}` on `{ra.script or '—'}`" if ra is not None else "—"
        lines.append(
            f"\nStopped by author after {len(fix_result.fixes_applied)} fix(es); "
            f"next proposal rejected: {rejected_desc}."
        )

    if fix_result.final_gaps:
        lines.append(f"\nRemaining gaps after FIX ({len(fix_result.final_gaps)}):")
        for g in fix_result.final_gaps:
            lines.append(f"- `{g.kind.value}`: {g.exhibit or g.location or '—'}")

    with report.open("a") as f:
        f.write("\n".join(lines) + "\n")
