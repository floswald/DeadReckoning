"""FIX must never rewrite an output path that is assembled at runtime.

GRAPH's regexes capture only the literal piece of a write call. When the
path is built from a variable or macro (`file.path(outdir, "fig.pdf")`,
`"$figs/fig.pdf"`, `f"{OUT}/fig.pdf"`, `OUT * "/fig.pdf"`, ...), the
literal's basename matches the exhibit, GRAPH reports
`script_writes_wrong_path`, and a naive literal replace inside the
path-building expression breaks a script that already wrote the right file
(doubled directories, a TypeError on `"out/x.pdf" % OUT`, a dropped macro).

Every case below has its exhibit already on disk at the expected location,
produced correctly at runtime. FIX must leave every script byte-for-byte
unchanged, keep the gap open, and still fix a genuine literal wrong-path
case that comes after them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deadreckoning.fix_loop import (
    FixAction,
    FixLoopResult,
    append_fix_report,
    fix_write_path,
    is_safe_literal_rewrite,
    run_fix_loop,
)
from deadreckoning.graph import _resolve_path_calls, build_graph
from deadreckoning.models import GapKind

FIG_DIR = "output/figures"

# (script filename, script source, exhibit basenames it produces at runtime)
DYNAMIC_CASES = [
    # --- original six ---
    ("a.R", 'outdir <- "output/figures"\nggsave(file.path(outdir, "figA.pdf"), p)\n', ["figA.pdf"]),
    ("b.py", 'import os\nOUT = "output/figures"\nplt.savefig(os.path.join(OUT, "figB.pdf"))\n', ["figB.pdf"]),
    ("c.do", 'global figs "output/figures"\ngraph export "$figs/figC.pdf", replace\n', ["figC.pdf"]),
    ("d.py", 'OUT = "output/figures"\nplt.savefig(f"{OUT}/figD.pdf")\n', ["figD.pdf"]),
    ("e.R", 'for (i in 1:3) ggsave(paste0("output/figures/fig", i, ".pdf"), p)\n', ["fig3.pdf"]),
    ("f.do", "graph export $figs/figE.pdf, replace\n", ["figE.pdf"]),
    # --- adversarial review: operators, builders, interpolation ---
    ("h.R", 'ggsave(sprintf("%s/R1.pdf", outdir), p)\n', ["R1.pdf"]),
    ("j.jl", 'savefig(p, OUT * "/J1.pdf")\nsavefig(p, joinpath(OUT, "J2.pdf"))\nsavefig(p, "$OUT/J3.pdf")\n',
     ["J1.pdf", "J2.pdf", "J3.pdf"]),
    ("m.m", "saveas(fig, fullfile(outdir, 'M1.pdf'));\nsaveas(fig, [outdir '/M2.pdf']);\n", ["M1.pdf", "M2.pdf"]),
    ("p.py", 'plt.savefig(OUT + "/P1.pdf")\nplt.savefig(Path(OUT) / "P2.pdf")\nplt.savefig("%s/P3.pdf" % OUT)\n',
     ["P1.pdf", "P2.pdf", "P3.pdf"]),
]


def _make_project(root: Path, cases, extra_scripts=()) -> None:
    (root / "code").mkdir(parents=True)
    (root / FIG_DIR).mkdir(parents=True)
    tex = []
    for name, src, figs in list(cases) + list(extra_scripts):
        (root / "code" / name).write_text(src)
        for fig in figs:
            (root / FIG_DIR / fig).write_text("x")
            tex.append(rf"\includegraphics{{{FIG_DIR}/{fig}}}")
    (root / "paper.tex").write_text("\n".join(tex) + "\n")


@pytest.mark.parametrize("name,src,figs", DYNAMIC_CASES, ids=[c[0] for c in DYNAMIC_CASES])
def test_fix_loop_leaves_runtime_built_path_untouched(tmp_path, name, src, figs):
    _make_project(tmp_path, [(name, src, figs)])
    graph = build_graph(tmp_path)

    result, _ = run_fix_loop(tmp_path, graph)

    assert (tmp_path / "code" / name).read_text() == src
    assert result.fixes_applied == []
    assert result.converged
    assert result.error is None


def test_all_dynamic_cases_together_then_genuine_fix_still_applied(tmp_path):
    """Unappliable fixes must not stop the loop: a genuine literal
    wrong-path case listed *after* all of them in paper.tex is still fixed."""
    genuine = ("g.R", 'ggsave("figG.pdf", p)\n', ["figG.pdf"])
    _make_project(tmp_path, DYNAMIC_CASES, extra_scripts=[genuine])
    graph = build_graph(tmp_path)

    result, updated = run_fix_loop(tmp_path, graph)

    for name, src, _ in DYNAMIC_CASES:
        assert (tmp_path / "code" / name).read_text() == src, name
    assert (tmp_path / "code" / "g.R").read_text() == 'ggsave("output/figures/figG.pdf", p)\n'
    assert [a.new_path for a in result.fixes_applied] == ["output/figures/figG.pdf"]
    assert result.skipped_fixes  # dynamic cases recorded, not silently dropped
    assert result.converged and result.error is None
    still_open = {str(g.exhibit) for g in updated.gaps if g.kind == GapKind.script_writes_wrong_path}
    assert "output/figures/figG.pdf" not in still_open


def test_max_iterations_counts_applied_fixes_only(tmp_path):
    """Skipped fixes must not consume the iteration budget: 3 genuine fixes
    behind many skips still all apply with max_iterations=3."""
    genuine = [(f"g{i}.R", f'ggsave("figG{i}.pdf", p)\n', [f"figG{i}.pdf"]) for i in range(3)]
    _make_project(tmp_path, DYNAMIC_CASES, extra_scripts=genuine)

    result, _ = run_fix_loop(tmp_path, build_graph(tmp_path), max_iterations=3)

    assert len(result.fixes_applied) == 3
    assert result.converged and result.error is None


def test_skip_cap_stops_a_dispatcher_that_repeats_itself(tmp_path):
    """A custom dispatcher re-proposing the same unappliable fix forever
    must not hang the loop."""
    class Stuck:
        def next_fix(self, gaps, context):
            return FixAction(kind="fix_write_path", script=Path("nope.R"),
                             old_path="a.pdf", new_path="b.pdf")

    _make_project(tmp_path, [])
    result, _ = run_fix_loop(tmp_path, build_graph(tmp_path), dispatcher=Stuck(), max_iterations=5)
    assert not result.converged
    assert result.error and "could not be applied" in result.error
    assert len(result.skipped_fixes) == 5  # 0 initial gaps + max_iterations


def test_skipped_fixes_listed_in_agent_report(tmp_path):
    fr = FixLoopResult(
        iterations=2, converged=True,
        skipped_fixes=[FixAction(kind="fix_write_path", script=Path("code/a.R"),
                                 old_path="figA.pdf", new_path="output/figures/figA.pdf")],
    )
    append_fix_report(tmp_path, fr)
    report = (tmp_path / "AGENT_REPORT.md").read_text()
    assert "Not applied (1)" in report
    assert "`figA.pdf` → `output/figures/figA.pdf`" in report


# ---------------------------------------------------------------------------
# is_safe_literal_rewrite — the gate itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text,old,stata", [
    ('ggsave("fig1.pdf", plot = p)\n', "fig1.pdf", False),
    ("ggsave(filename = 'fig1.pdf', p)\n", "fig1.pdf", False),
    ('df %>% readr::write_csv("out.csv")\n', "out.csv", False),
    ('plt.savefig("fig1.pdf", dpi=300)\n', "fig1.pdf", False),
    ('savefig(p, "fig1.pdf")\n', "fig1.pdf", False),
    ("saveas(fig, 'fig1.pdf', 'pdf');\n", "fig1.pdf", False),
    ('stargazer(m1, m2,\n  out = "t1.tex")\n', "t1.tex", False),
    ('graph export "fig1.pdf", replace\n', "fig1.pdf", True),
    ('graph export "fig1.pdf"\n', "fig1.pdf", True),
    ('esttab m1 using "t1.tex", replace\n', "t1.tex", True),
])
def test_gate_allows_plain_literal_writes(text, old, stata):
    assert is_safe_literal_rewrite(text, old, stata=stata)


@pytest.mark.parametrize("text,old,stata", [
    ('ggsave(file.path(outdir, "fig1.pdf"))\n', "fig1.pdf", False),
    ('ggsave(here(outdir, "fig1.pdf"))\n', "fig1.pdf", False),
    ('ggsave(paste0(outdir, "fig1.pdf"))\n', "fig1.pdf", False),
    ('ggsave(glue("{outdir}/fig1.pdf"))\n', "{outdir}/fig1.pdf", False),
    ('plt.savefig(os.path.join(OUT, "fig1.pdf"))\n', "fig1.pdf", False),
    ('plt.savefig(f"{OUT}/fig1.pdf")\n', "{OUT}/fig1.pdf", False),
    ('plt.savefig(r"fig1.pdf")\n', "fig1.pdf", False),
    ('plt.savefig(OUT + "/fig1.pdf")\n', "/fig1.pdf", False),
    ('plt.savefig("fig1.pdf" + suffix)\n', "fig1.pdf", False),
    ('plt.savefig(Path(OUT) / "fig1.pdf")\n', "fig1.pdf", False),
    ('plt.savefig("{}/fig1.pdf".format(OUT))\n', "{}/fig1.pdf", False),
    ('savefig(p, raw"fig1.pdf")\n', "fig1.pdf", False),
    ('savefig(p, string(OUT, "fig1.pdf"))\n', "fig1.pdf", False),
    ("saveas(fig, [outdir 'fig1.pdf']);\n", "fig1.pdf", False),
    ("saveas(fig, fullfile(outdir, 'fig1.pdf'));\n", "fig1.pdf", False),
    # a custom wrapper is unknown → fail closed
    ('save_plot(p, "fig1.pdf")\n', "fig1.pdf", False),
    # literal bound to a variable, not passed to a writer
    ('f <- "fig1.pdf"\nggsave(f)\n', "fig1.pdf", False),
    # written by ggsave, but also used as a fragment elsewhere
    ('ggsave("fig1.pdf")\nx <- paste0(d, "fig1.pdf")\n', "fig1.pdf", False),
    ('graph export "$figs/fig1.pdf", replace\n', "$figs/fig1.pdf", True),
    ("graph export \"`out'/fig1.pdf\", replace\n", "`out'/fig1.pdf", True),
    ('local f "fig1.pdf"\ngraph export `f\'\n', "fig1.pdf", True),
])
def test_gate_refuses_runtime_built_paths(text, old, stata):
    assert not is_safe_literal_rewrite(text, old, stata=stata)


def test_fix_write_path_refusal_leaves_file_untouched(tmp_path):
    src = 'plt.savefig("%s/P3.pdf" % OUT)\n'
    (tmp_path / "p.py").write_text(src)
    ok = fix_write_path(tmp_path, FixAction(
        kind="fix_write_path", script=Path("p.py"),
        old_path="%s/P3.pdf", new_path="output/figures/P3.pdf",
    ))
    assert not ok
    assert (tmp_path / "p.py").read_text() == src


# ---------------------------------------------------------------------------
# GRAPH: _resolve_path_calls must not drop variable arguments
# ---------------------------------------------------------------------------


def test_resolve_path_calls_keeps_variable_joins_intact():
    text = 'ggsave(file.path(outdir, "figA.pdf"), p)\n'
    assert _resolve_path_calls(text) == text


def test_resolve_path_calls_still_collapses_all_literal_joins():
    assert _resolve_path_calls('ggsave(here("output", "figures", "H1.pdf"))') == \
        'ggsave("output/figures/H1.pdf")'
    assert _resolve_path_calls("ggsave(file.path('out', 'f.pdf'))") == 'ggsave("out/f.pdf")'


def test_all_literal_here_join_is_exact_match_no_gap(tmp_path):
    _make_project(tmp_path, [("h.R", 'ggsave(here("output", "figures", "H1.pdf"), p)\n', ["H1.pdf"])])
    graph = build_graph(tmp_path)
    ex = next(e for e in graph.exhibits if e.tex_path.name == "H1.pdf")
    assert ex.source is not None and not ex.path_mismatch
    assert not [g for g in graph.gaps if g.exhibit == ex.tex_path]


# ---------------------------------------------------------------------------
# LLM-FIX must not undo the guard by another route
# ---------------------------------------------------------------------------

from unittest.mock import MagicMock  # noqa: E402

from deadreckoning.fix_loop import apply_fix, is_runtime_built_write, run_llm_fix_loop  # noqa: E402
from deadreckoning.llm_dispatcher import LLMDispatcher  # noqa: E402


def test_llm_rewrite_path_refuses_runtime_built_fragment(tmp_path):
    """For every wrong-path gap GRAPH reports on a dynamic case, an LLM
    `rewrite_path` using the exact literal GRAPH captured must be refused."""
    _make_project(tmp_path, DYNAMIC_CASES)
    graph = build_graph(tmp_path)
    by_ex = {e.tex_path: e for e in graph.exhibits}
    gaps = [g for g in graph.gaps if g.kind == GapKind.script_writes_wrong_path]
    assert len(gaps) >= 13
    for g in gaps:
        src = by_ex[g.exhibit].source
        old = str(src.written_path)
        before = src.script.read_text()
        if src.script.name != "f.do":  # f.do is unquoted Stata: never matchable
            assert f'"{old}"' in before or f"'{old}'" in before, old  # literal really present
        action = FixAction(kind="rewrite_path", script=src.script,
                           old_path=old, new_path=str(g.exhibit))
        assert not apply_fix(tmp_path, action), old
        assert src.script.read_text() == before


@pytest.mark.parametrize("src,old,name", [
    ('df <- read.csv("/Users/jane/Dropbox/x.csv")\n', "/Users/jane/Dropbox/x.csv", "r.R"),
    ('root <- "/Users/jane/Dropbox/paper"\n', "/Users/jane/Dropbox/paper", "r.R"),
    ('df = pd.read_csv("/Users/jane/x.csv")\n', "/Users/jane/x.csv", "p.py"),
    ('use "/Users/jane/x.dta", clear\n', "/Users/jane/x.dta", "s.do"),
])
def test_llm_rewrite_path_still_rewrites_plain_literals(tmp_path, src, old, name):
    (tmp_path / name).write_text(src)
    action = FixAction(kind="rewrite_path", script=Path(name), old_path=old, new_path="data/x")
    assert apply_fix(tmp_path, action)
    assert '"data/x"' in (tmp_path / name).read_text()


def test_is_runtime_built_write_flags_dynamic_not_genuine(tmp_path):
    genuine = ("g.R", 'ggsave("figG.pdf", p)\n', ["figG.pdf"])
    _make_project(tmp_path, DYNAMIC_CASES, extra_scripts=[genuine])
    graph = build_graph(tmp_path)
    wrong = {str(g.exhibit): g for g in graph.gaps if g.kind == GapKind.script_writes_wrong_path}
    assert not is_runtime_built_write(wrong.pop("output/figures/figG.pdf"), graph)
    assert wrong  # every remaining one is a dynamic case
    for ex, gap in wrong.items():
        assert is_runtime_built_write(gap, graph), ex


def test_llm_dispatcher_does_not_see_runtime_built_gaps(tmp_path):
    """Only dynamic wrong-path gaps open, no stderr → LLM is never called."""
    _make_project(tmp_path, [c for c in DYNAMIC_CASES if c[0] != "e.R"])  # e.R → no_source gap
    graph = build_graph(tmp_path)
    assert graph.gaps and all(g.kind == GapKind.script_writes_wrong_path for g in graph.gaps)
    client = MagicMock()
    d = LLMDispatcher(client=client)
    from deadreckoning.fix_loop import FixContext
    assert d.next_fix(graph.gaps, FixContext(working_copy=tmp_path, graph=graph)) is None
    client.messages.create.assert_not_called()


def test_llm_fix_loop_unapplied_approved_fix_is_not_success(tmp_path):
    """An approved fix that changes nothing must not report converged."""
    _make_project(tmp_path, DYNAMIC_CASES)
    action = FixAction(kind="fix_write_path", script=Path("code/a.R"),
                       old_path="figA.pdf", new_path="output/figures/figA.pdf")

    class OneShot:
        def next_fix(self, gaps, context):
            return action

    result, _ = run_llm_fix_loop(tmp_path, build_graph(tmp_path), dispatcher=OneShot(),
                                 approve_fn=lambda a: True)
    assert not result.converged
    assert result.skipped_fixes == [action]
    assert result.error and "could not be applied" in result.error
    assert (tmp_path / "code" / "a.R").read_text() == DYNAMIC_CASES[0][1]
