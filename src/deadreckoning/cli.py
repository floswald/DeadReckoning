"""Command-line interface for DeadReckoning."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

from .orchestrator import STOP_AFTER_STEPS


# ---------------------------------------------------------------------------
# ANSI helpers (no deps; fall back to plain if not a tty)
# ---------------------------------------------------------------------------

_USE_COLOR = sys.stdout.isatty()


def _c(text: str, code: str) -> str:
    if not _USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def _green(t: str) -> str:   return _c(t, "32")
def _red(t: str) -> str:     return _c(t, "31")
def _yellow(t: str) -> str:  return _c(t, "33")
def _cyan(t: str) -> str:    return _c(t, "36")
def _bold(t: str) -> str:    return _c(t, "1")
def _dim(t: str) -> str:     return _c(t, "2")

_OK   = _green("✓")
_FAIL = _red("✗")
_WARN = _yellow("!")


def _parse_restricted_override(raw: str | None) -> bool | None:
    """--restricted-override {yes,no} -> bool, for non-interactive re-ask (§4.2)."""
    if raw is None:
        return None
    return raw.strip().lower() in ("y", "yes", "true", "1")


def _gate_restricted(project: Path, args: argparse.Namespace):
    """
    §4.2 — returns the RestrictedStatus to abort on, or None if clear to
    proceed. A filename-heuristic hit (census, psid, nda, ...) is a lead,
    not proof, so it's never trusted on its own: re-ask via
    ``--restricted-override {yes,no}`` (scripted) or an interactive
    prompt, and only abort if that confirms the data really is
    restricted. No TTY and no override flag fails safe (abort) — same
    as before this existed, just no longer fooled by a bare filename.
    """
    from .confidentiality import check_restricted, confirm_restricted_hit

    restricted = check_restricted(project)
    if not restricted.is_restricted:
        return None

    override_answer = _parse_restricted_override(getattr(args, "restricted_override", None))
    if override_answer is not None:
        still_restricted = confirm_restricted_hit(restricted, answer=override_answer)
    elif sys.stdin.isatty():
        still_restricted = confirm_restricted_hit(restricted)
    else:
        still_restricted = True  # no way to ask — fail safe

    return restricted if still_restricted else None


def _prefix() -> str:
    """`[dr]` tag prepended to the startup banner — cyan+bold, dims to plain text with --no-color."""
    return _bold(_cyan("[dr]"))


def _print_banner() -> None:
    print(f"{_prefix()} {_bold('DeadReckoning')} {_dim('— reconstructing your replication package')}")


# ---------------------------------------------------------------------------
# JSON serialization
# ---------------------------------------------------------------------------

def _to_jsonable(obj: Any) -> Any:
    """Recursively make an object JSON-serializable."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, list):
        return [_to_jsonable(v) for v in obj]
    if isinstance(obj, dict):
        return {(str(k) if isinstance(k, Path) else k): _to_jsonable(v) for k, v in obj.items()}
    # pydantic BaseModel
    try:
        return _to_jsonable(obj.model_dump())
    except AttributeError:
        pass
    # dataclass
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return _to_jsonable(dataclasses.asdict(obj))
    # enum
    if hasattr(obj, "value"):
        return obj.value
    return str(obj)


# ---------------------------------------------------------------------------
# Gap table printer
# ---------------------------------------------------------------------------

_GAP_LABELS = {
    "exhibit_no_source_script":   "no source script",
    "inline_table":               "inline table",
    "inline_statistic":           "inline statistic",
    "exhibit_missing_from_disk":  "file missing",
    "script_writes_wrong_path":   "path mismatch",
}


def _print_gap_table(graph: Any) -> None:
    gaps = graph.gaps
    if not gaps:
        print(f"  {_OK} no gaps found")
        return

    col_w = max(len(str(g.exhibit or g.location or "—")) for g in gaps) + 2
    print(f"  {_bold('Gap'):<{col_w+2}}  {_bold('Kind')}")
    print(f"  {'—'*col_w}  {'—'*24}")
    for gap in gaps:
        label = str(gap.exhibit or gap.location or "—")
        kind  = _GAP_LABELS.get(gap.kind.value if hasattr(gap.kind, 'value') else gap.kind, str(gap.kind))
        print(f"  {_red(label):<{col_w+9}}  {kind}")


# ---------------------------------------------------------------------------
# sub-command: graph
# ---------------------------------------------------------------------------

def _cmd_graph(args: argparse.Namespace) -> int:
    from .graph import build_graph

    project = Path(args.project).resolve()
    if not project.exists():
        print(f"{_FAIL} path not found: {project}", file=sys.stderr)
        return 1

    restricted = _gate_restricted(project, args)
    if restricted is not None:
        print(f"{_FAIL} restricted data: {restricted.reason}", file=sys.stderr)
        print(f"  {_dim('re-run with --restricted-override no once confirmed this is not restricted')}", file=sys.stderr)
        return 1

    graph = build_graph(project)

    if args.json:
        print(json.dumps(_to_jsonable(graph), indent=2, default=str))
        return 0 if graph.is_complete else 1

    print(_bold(f"\nDependency graph — {project.name}"))
    print(f"  tex files  : {len(graph.tex_files)}")
    print(f"  exhibits   : {len(graph.exhibits)}")
    print(f"  gaps       : {len(graph.gaps)}")
    print()
    _print_gap_table(graph)
    print()
    return 0 if graph.is_complete else 1


# ---------------------------------------------------------------------------
# sub-command: check
# ---------------------------------------------------------------------------

def _cmd_check(args: argparse.Namespace) -> int:
    from .capture import capture_env
    from .graph import build_graph

    project = Path(args.project).resolve()
    if not project.exists():
        print(f"{_FAIL} path not found: {project}", file=sys.stderr)
        return 1

    restricted = _gate_restricted(project, args)
    if restricted is not None:
        print(f"{_FAIL} restricted data: {restricted.reason}", file=sys.stderr)
        print(f"  {_dim('re-run with --restricted-override no once confirmed this is not restricted')}", file=sys.stderr)
        return 1

    graph = build_graph(project)
    env   = capture_env(project)

    if args.json:
        print(json.dumps({"graph": _to_jsonable(graph), "env": _to_jsonable(env)}, indent=2, default=str))
        return 0 if graph.is_complete else 1

    print(_bold(f"\nCheck — {project.name}"))

    print(f"\n  {_bold('Environment')}")
    pin_ok = env.pin_method.value != "unknown"
    icon   = _OK if pin_ok else _WARN
    print(f"  {icon} language    : {env.language}")
    print(f"  {icon} pin method  : {env.pin_method.value}")
    if env.snapshot_date:
        print(f"  {_OK} snapshot    : {env.snapshot_date}")
    print(f"  {_dim('packages')}   : {len(env.packages)}")
    print(f"  {_dim('confidence')} : {env.confidence:.0%}")

    print(f"\n  {_bold('Dependency graph')}")
    print(f"  exhibits : {len(graph.exhibits)}")
    print(f"  gaps     : {len(graph.gaps)}")
    _print_gap_table(graph)
    print()
    return 0 if graph.is_complete else 1


# ---------------------------------------------------------------------------
# sub-command: run
# ---------------------------------------------------------------------------

def _collect_intake(args: argparse.Namespace):
    """
    §4.1: ask before opening anything. Returns IntakeResult or None.

    --skip-intake       : explicit opt-out; relies solely on filename-based detection (§4.2)
    --answers-file PATH : JSON dict of pre-supplied answers (CI / scripted use)
    otherwise           : interactive questionnaire if stdin is a TTY;
                          if not a TTY and no answers file, skip with a warning
                          rather than hang waiting on stdin.

    §4.2: if the author said "no" up front (or we never got to ask) but a
    filename later matches the restricted-data heuristic, that's a lead,
    not proof — a project can legitimately contain files named `census`
    or `psid`. So this re-asks specifically about that hit rather than
    silently switching into restricted mode, and bakes the answer into
    the returned IntakeResult (`restricted_data` if confirmed genuinely
    restricted, `restricted_override_safe` if confirmed a false alarm).
    """
    from .intake import questionnaire
    from .models import IntakeResult

    if args.skip_intake:
        intake = None
    elif args.answers_file:
        answers = json.loads(Path(args.answers_file).read_text())
        intake = questionnaire(answers=answers)
    elif sys.stdin.isatty():
        intake = questionnaire()
    else:
        if not args.json:
            print(f"{_WARN} no TTY and no --answers-file — skipping intake questionnaire "
                  "(relying on filename-based restricted-data detection only)")
        intake = None

    if intake is not None and intake.restricted_data:
        return intake  # author already confirmed yes — nothing to re-ask

    project_raw = getattr(args, "project", None)
    project = Path(project_raw).resolve() if project_raw else None
    if project is None or not project.exists():
        return intake

    from .confidentiality import check_restricted, confirm_restricted_hit

    restricted = check_restricted(project)
    if not restricted.is_restricted:
        return intake

    override_answer = _parse_restricted_override(getattr(args, "restricted_override", None))
    if override_answer is not None:
        confirmed_restricted = confirm_restricted_hit(restricted, answer=override_answer)
    elif sys.stdin.isatty():
        confirmed_restricted = confirm_restricted_hit(restricted)
    else:
        confirmed_restricted = True  # no way to ask — fail safe

    if intake is None:
        intake = IntakeResult()
    if confirmed_restricted:
        intake.restricted_data = True
    else:
        intake.restricted_override_safe = True
    return intake


def _cmd_run(args: argparse.Namespace) -> int:
    from .orchestrator import run_pipeline

    project = Path(args.project).resolve()
    if not project.exists():
        print(f"{_FAIL} path not found: {project}", file=sys.stderr)
        return 1

    intake = _collect_intake(args)

    if not args.json:
        print(_bold(f"\nRunning pipeline — {project.name}"))

    # Approval gate for LLM-FIX (#28): auto-approve if asked, or if stdin
    # isn't a TTY (same fail-safe pattern as _collect_intake) — otherwise
    # run_pipeline's default is the real interactive y/n prompt.
    approve_fn = None
    if getattr(args, "auto_approve_fixes", False) or not sys.stdin.isatty():
        approve_fn = lambda action: True

    result = run_pipeline(
        project,
        master_script=args.master_script or None,
        skip_docker=args.skip_docker,
        stata_image=args.stata_image or None,
        stata_license=Path(args.stata_license) if args.stata_license else None,
        intake=intake,
        stop_after=args.stop_after,
        approve_fn=approve_fn,
    )

    if not args.json:
        print(f"  {_bold(_cyan('working copy'))}: {result.working_copy}")
        print(_dim("  (original untouched)"))

    stopped_early = args.stop_after is not None and not result.error and not result.needs_author_input

    if args.json:
        print(json.dumps(_to_jsonable(result), indent=2, default=str))
        if result.needs_author_input:
            return 2
        if stopped_early:
            return 0
        return 0 if (not result.error and result.native_ok) else 1

    print(f"\n  {'step':<22}  result")
    print(f"  {'—'*22}  {'—'*20}")

    def _row(step: str, ok: bool | None, note: str = "") -> None:
        if ok is None:
            icon = _dim("—")
        elif ok:
            icon = _OK
        else:
            icon = _FAIL
        suffix = f"  {_dim(note)}" if note else ""
        print(f"  {step:<22}  {icon}{suffix}")

    def _row_detect() -> None:
        _row("DETECT", not result.restricted.is_restricted)

    def _row_graph() -> None:
        _row("GRAPH", result.graph is not None,
             f"{len(result.graph.gaps)} gap(s)" if result.graph else "")

    def _row_capture() -> None:
        _row("CAPTURE", result.env_spec is not None,
             result.env_spec.pin_method.value if result.env_spec else "")

    def _row_scan() -> None:
        _row("SCAN", result.scan is not None,
             f"{len(result.scan.used_packages)} pkg(s), "
             f"{len(result.scan.external_paths)} ext path(s)" if result.scan else "")

    def _row_resolve() -> None:
        _row("RESOLVE", result.resolve is not None,
             f"{result.resolve.rewrite_count} rewrite(s)" if result.resolve else "")

    def _row_ask() -> None:
        if result.needs_author_input:
            n_q = len(result.ask.questions) if result.ask else 0
            _row("ASK", False, f"{n_q} question(s) — edit QUESTIONS.md and re-run")
        elif result.ask and result.ask.questions:
            _row("ASK", True, f"{len(result.ask.responses)} response(s) received")

    def _row_fix() -> None:
        _row("FIX", result.fix_loop is not None and result.fix_loop.converged,
             f"{len(result.fix_loop.fixes_applied)} fix(es)" if result.fix_loop else "skipped")

    def _row_llm_fix() -> None:
        if result.llm_fix_loop is not None:
            _row("LLM-FIX", result.llm_fix_loop.converged,
                 f"{len(result.llm_fix_loop.fixes_applied)} fix(es), "
                 f"{result.llm_fix_loop.iterations} iter(s)")

    def _row_run() -> None:
        _row("RUN (native)", result.native_run.success if result.native_run else None,
             f"rc={result.native_run.returncode}" if result.native_run else "skipped")

    def _row_validate() -> None:
        _row("VALIDATE (native)", result.native_validation is not None and result.native_validation.success
             if result.native_validation else None,
             "" if not result.native_validation else
             f"{len(result.native_validation.missing)} missing")

    # Printed in pipeline order; stop right after the row matching
    # --stop-after so later rows (which never ran) aren't shown as failures.
    for key, row_fn in (
        ("detect", _row_detect),
        ("graph", _row_graph),
        ("capture", _row_capture),
        ("scan", _row_scan),
        ("resolve", _row_resolve),
        ("ask", _row_ask),
        ("fix", _row_fix),
        ("llm-fix", _row_llm_fix),
        ("run", _row_run),
        ("validate", _row_validate),
    ):
        row_fn()
        if args.stop_after == key:
            break
        if key == "ask" and result.needs_author_input:
            break
    else:
        if not args.skip_docker:
            _row("GENERATE",      result.dockerfile is not None)
            _row("BUILD (docker)", result.docker_build.success if result.docker_build else None,
                 "" if not result.docker_build else ("" if result.docker_build.success else "see logs"))
            _row("VALIDATE (docker)", result.container_ok if result.container_validation else None)

    print()
    if result.needs_author_input:
        print(f"  {_WARN} {_bold('WAITING')}: author input required")
        print(f"  {_dim('Edit QUESTIONS.md in the working copy and re-run.')}")
    elif stopped_early:
        print(f"  {_dim(f'stopped after --stop-after={args.stop_after}')}")
    elif result.error:
        print(f"  {_FAIL} {_bold('FAILED')}: {result.error}")
    else:
        print(f"  {_OK} {_bold('PASSED')}")
    print()

    if result.needs_author_input:
        return 2
    if stopped_early:
        return 0
    ok = not result.error and result.native_ok
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# sub-command: detect-stata
# ---------------------------------------------------------------------------

def _cmd_detect_stata(args: argparse.Namespace) -> int:
    from .stata import detect_stata

    install = detect_stata()

    if args.json:
        print(json.dumps(_to_jsonable(install), indent=2, default=str))
        return 0 if install.found else 1

    if install.found:
        loc = f"(on PATH)" if install.on_path else f"(at {install.hint_path})"
        flavor = f" [{install.flavor}]" if install.flavor else ""
        ver    = f" v{install.version}"  if install.version else ""
        print(f"  {_OK} Stata{flavor}{ver}  {_green(install.binary)}  {_dim(loc)}")
        for b, reason in install.rejected:
            print(f"  {_WARN} skipped {b}: {reason}")
    else:
        print(f"  {_FAIL} Stata not found")
        if install.advice:
            print(f"\n  {_WARN} {install.advice}")

    return 0 if install.found else 1


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        prog="deadreckoning",
        description="Reconstruct and validate computational replication packages.",
    )
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI color output")
    sub = parser.add_subparsers(dest="command", required=True)

    # graph
    p_graph = sub.add_parser("graph", help="Build dependency graph and print gap report")
    p_graph.add_argument("project", help="Path to project directory")
    p_graph.add_argument("--restricted-override", metavar="{yes,no}", choices=("yes", "no"),
                       help="Answer to the restricted-data re-ask (§4.2) non-interactively, "
                            "if a filename heuristic hit fires. 'no' = confirmed false positive.")
    p_graph.add_argument("--json", action="store_true", help="Machine-readable JSON output")

    # check
    p_check = sub.add_parser("check", help="GRAPH + CAPTURE; no execution")
    p_check.add_argument("project", help="Path to project directory")
    p_check.add_argument("--restricted-override", metavar="{yes,no}", choices=("yes", "no"),
                       help="Answer to the restricted-data re-ask (§4.2) non-interactively, "
                            "if a filename heuristic hit fires. 'no' = confirmed false positive.")
    p_check.add_argument("--json", action="store_true", help="Machine-readable JSON output")

    # run
    p_run = sub.add_parser("run", help="Full pipeline: DETECT → RUN → VALIDATE [→ Docker]")
    p_run.add_argument("project", help="Path to project directory")
    p_run.add_argument("--master-script", metavar="SCRIPT",
                       help="Override auto-detected master script (e.g. code/run.R)")
    p_run.add_argument("--skip-docker", action=argparse.BooleanOptionalAction, default=True,
                       help="Skip Docker steps (default: skip; use --no-skip-docker to enable)")
    p_run.add_argument("--stata-image", metavar="IMAGE",
                       help="Pre-built private Stata Docker image tag "
                            "(e.g. dataeditors/stata18_5-mp:2025-02-26) — "
                            "cannot be inferred from disk, no public base image exists")
    p_run.add_argument("--stata-license", metavar="PATH",
                       help="Host path to stata.lic, bind-mounted read-only at container run time")
    p_run.add_argument("--answers-file", metavar="PATH",
                       help="JSON file of pre-supplied intake answers (non-interactive; for CI/scripts)")
    p_run.add_argument("--skip-intake", action="store_true",
                       help="Skip the intake questionnaire entirely (relies solely on "
                            "filename-based restricted-data detection)")
    p_run.add_argument("--restricted-override", metavar="{yes,no}", choices=("yes", "no"),
                       help="Answer to the restricted-data re-ask (§4.2) non-interactively, "
                            "if a filename heuristic hit fires. 'no' = confirmed false positive.")
    p_run.add_argument("--stop-after", metavar="STEP", choices=STOP_AFTER_STEPS, default=None,
                       help=f"Halt right after the named step, for narrating one step at a "
                            f"time (choices: {', '.join(STOP_AFTER_STEPS)})")
    p_run.add_argument("--auto-approve-fixes", action="store_true",
                       help="Apply every LLM-FIX proposal without a per-action y/n prompt "
                            "(default: off — approval required). Also used automatically "
                            "when stdin isn't a TTY.")
    p_run.add_argument("--json", action="store_true", help="Machine-readable JSON output")

    # detect-stata
    p_stata = sub.add_parser("detect-stata", help="Print Stata detection result and advice")
    p_stata.add_argument("--json", action="store_true", help="Machine-readable JSON output")

    args = parser.parse_args()

    if args.no_color:
        global _USE_COLOR
        _USE_COLOR = False

    if not getattr(args, "json", False):
        _print_banner()

    dispatch = {
        "graph":         _cmd_graph,
        "check":         _cmd_check,
        "run":           _cmd_run,
        "detect-stata":  _cmd_detect_stata,
    }
    sys.exit(dispatch[args.command](args))


if __name__ == "__main__":
    main()
