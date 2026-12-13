"""Smoke test for the LandUse demo script (demo/run_demo_landuse.py).

The rigged renamed-file bug (code references FRA_base.dta, disk has
FRA_base_v2.dta) is a GRAPH-level `input_missing_from_disk` gap, which is
a *blocking* ASK question — so the pipeline now halts at ASK, writing
QUESTIONS.md, before ever reaching native RUN or the LLM fix loop. That
makes the end-to-end run deterministic and dependency-free (no Stata
install, no ANTHROPIC_API_KEY needed to observe it) — it was previously
marked local+stata+llm back when ASK didn't catch this gap and the run
actually fell through to a live Stata execution + Claude fix.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
FIXTURE = REPO_ROOT / "demo" / "landuse_real"

sys.path.insert(0, str(REPO_ROOT / "demo"))
sys.path.insert(0, str(REPO_ROOT / "src"))


# ---------------------------------------------------------------------------
# Fixture sanity — no Stata/LLM needed
# ---------------------------------------------------------------------------


def test_fixture_script_and_data_present():
    assert (FIXTURE / "code" / "stata" / "figure1.do").exists()
    assert (FIXTURE / "data" / "raw" / "FRA_base_v2.dta").exists()


def test_fixture_excludes_restricted_paths():
    """not-shared/ and data/CASD/ must never be copied into this fixture."""
    assert not (FIXTURE / "not-shared").exists()
    assert not (FIXTURE / "data" / "CASD").exists()


def test_fixture_rigs_exactly_one_bug():
    """Script still references the pre-rename filename; disk has the renamed one."""
    script_text = (FIXTURE / "code" / "stata" / "figure1.do").read_text()
    assert 'use "data/raw/FRA_base.dta"' in script_text
    assert "FRA_base_v2" not in script_text
    assert not (FIXTURE / "data" / "raw" / "FRA_base.dta").exists()


def test_fixture_not_restricted():
    from deadreckoning.confidentiality import check_restricted

    status = check_restricted(FIXTURE)
    assert status.is_restricted is False


def test_scan_finds_no_external_paths():
    """The renamed-file bug is invisible to a static scan — plain relative path."""
    from deadreckoning.scan import scan_scripts

    scan = scan_scripts(FIXTURE)
    assert not scan.has_external_paths


# ---------------------------------------------------------------------------
# Full pipeline — halts at ASK; no Stata/LLM needed to reach that point
# ---------------------------------------------------------------------------


def test_demo_script_halts_at_ask_for_renamed_file(capsys):
    import run_demo_landuse

    run_demo_landuse.main(terse=True)

    out = capsys.readouterr().out
    assert "restricted: False" in out
    assert "author input required: True" in out
    assert "QUESTIONS.md written" in out
