"""Stata flavor/license detection — fake binaries, no real Stata needed."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from deadreckoning import stata
from deadreckoning.stata import ENV_OVERRIDE, detect_stata, run_stata

_FAKE = """#!/bin/bash
# fake stata: `-b do X.do` -> writes X.log
f="$3"; log="${{f%.do}}.log"
{body}
"""

OK = 'printf ". display 1\\n1\\n\\nend of do-file\\n" > "$log"'
EXPIRED = 'printf "Stata license: x\\nYour license has expired\\n" > "$log"'
NOLOG = "exit 0"
FAILS = 'printf ". bad\\nr(199);\\n" > "$log"'


def _fake(directory: Path, name: str, body: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    p = directory / name
    p.write_text(_FAKE.format(body=body))
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return p


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.delenv(ENV_OVERRIDE, raising=False)
    monkeypatch.setattr(stata, "_KNOWN_PATHS", {})
    monkeypatch.setattr(stata, "_query_version", lambda b: None)
    stata._detect_cached.cache_clear()
    yield
    stata._detect_cached.cache_clear()


def _path(monkeypatch, *dirs: Path):
    monkeypatch.setenv("PATH", ":".join(str(d) for d in dirs) + ":/usr/bin:/bin")


def test_unlicensed_mp_skipped_for_licensed_se(tmp_path, monkeypatch):
    _fake(tmp_path / "a", "stata-mp", EXPIRED)
    se = _fake(tmp_path / "b", "stata-se", OK)
    _path(monkeypatch, tmp_path / "a", tmp_path / "b")
    inst = detect_stata()
    assert inst.found and inst.binary == str(se) and inst.flavor == "SE"
    assert [Path(b).name for b, _ in inst.rejected] == ["stata-mp"]
    assert "expired" in inst.rejected[0][1]


def test_both_licensed_prefers_first_on_path(tmp_path, monkeypatch):
    mp = _fake(tmp_path, "stata-mp", OK)
    _fake(tmp_path, "stata-se", OK)
    _path(monkeypatch, tmp_path)
    inst = detect_stata()
    assert inst.binary == str(mp) and inst.flavor == "MP" and not inst.rejected


def test_old_install_earlier_on_path_does_not_hide_newer(tmp_path, monkeypatch):
    _fake(tmp_path / "old", "stata-se", EXPIRED)
    new = _fake(tmp_path / "new", "stata-se", OK)  # same name, later on PATH
    _path(monkeypatch, tmp_path / "old", tmp_path / "new")
    assert detect_stata().binary == str(new)


def test_none_usable_reports_reasons(tmp_path, monkeypatch):
    _fake(tmp_path, "stata-mp", EXPIRED)
    _fake(tmp_path, "stata-se", NOLOG)
    _path(monkeypatch, tmp_path)
    inst = detect_stata()
    assert not inst.found and inst.binary is None
    assert len(inst.rejected) == 2
    assert "none is usable" in inst.advice and "expired" in inst.advice


def test_known_path_fallback_when_not_on_path(tmp_path, monkeypatch):
    se = _fake(tmp_path / "app", "stata-se", OK)
    monkeypatch.setattr(stata, "_KNOWN_PATHS", {"linux": [str(tmp_path / "app")], "darwin": [str(tmp_path / "app")]})
    _path(monkeypatch, tmp_path / "empty")
    inst = detect_stata()
    assert inst.binary == str(se) and not inst.on_path and "PATH" in inst.advice


def test_env_override_wins_but_is_still_probed(tmp_path, monkeypatch):
    _fake(tmp_path, "stata-mp", OK)
    se = _fake(tmp_path / "x", "stata-se", OK)
    _path(monkeypatch, tmp_path)
    monkeypatch.setenv(ENV_OVERRIDE, str(se))
    assert detect_stata().binary == str(se)
    stata._detect_cached.cache_clear()
    bad = _fake(tmp_path / "y", "stata-se", EXPIRED)
    monkeypatch.setenv(ENV_OVERRIDE, str(bad))
    inst = detect_stata()
    assert inst.binary != str(bad) and any(b == str(bad) for b, _ in inst.rejected)


def test_run_stata_fails_on_license_even_with_exit_0(tmp_path):
    exp = _fake(tmp_path / "bin", "stata-se", EXPIRED)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "m.do").write_text("display 1\n")
    r = run_stata(proj, "m.do", str(exp))
    assert not r.success and r.license_error


def test_run_stata_fails_when_no_log(tmp_path):
    nolog = _fake(tmp_path / "bin", "stata-se", NOLOG)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "m.do").write_text("display 1\n")
    r = run_stata(proj, "m.do", str(nolog))
    assert not r.success and r.no_log


def test_run_stata_ok_and_r_code(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "m.do").write_text("display 1\n")
    assert run_stata(proj, "m.do", str(_fake(tmp_path / "ok", "s", OK))).success
    r = run_stata(proj, "m.do", str(_fake(tmp_path / "bad", "s", FAILS)))
    assert not r.success and r.error_code == 199
