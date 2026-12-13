"""CAPTURE discovers every language in a project, not just the first."""

from __future__ import annotations

from deadreckoning.capture import capture_all_envs, capture_env


def _mixed(tmp_path):
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "clean.R").write_text("x <- 1\n")
    (tmp_path / "code" / "combine.jl").write_text("using CSV\n")
    (tmp_path / "Project.toml").write_text('name = "demo"\n')
    return tmp_path


def test_r_and_julia_both_found(tmp_path):
    spec = capture_env(_mixed(tmp_path))
    assert spec.language == "Julia"  # Project.toml outranks bare *.R
    assert [e.language for e in spec.additional] == ["R"]
    assert spec.languages == ["Julia", "R"]


def test_single_language_has_no_additional(tmp_path):
    (tmp_path / "a.R").write_text("x <- 1\n")
    spec = capture_env(tmp_path)
    assert spec.language == "R"
    assert spec.additional == []
    assert spec.languages == ["R"]


def test_each_language_reported_once(tmp_path):
    (tmp_path / "Project.toml").write_text('name = "d"\n')
    (tmp_path / "a.jl").write_text("1\n")
    assert [e.language for e in capture_all_envs(tmp_path)] == ["Julia"]


def test_stata_r_python_together(tmp_path):
    (tmp_path / "a.do").write_text("use x\n")
    (tmp_path / "b.R").write_text("x <- 1\n")
    (tmp_path / "c.py").write_text("x = 1\n")
    assert {l.lower() for l in capture_env(tmp_path).languages} == {"stata", "r", "python"}


def test_empty_project_unknown(tmp_path):
    assert capture_env(tmp_path).language == "unknown"


def test_manifest_julia_version_captured(tmp_path):
    (tmp_path / "Manifest.toml").write_text('julia_version = "1.13.4"\nmanifest_format = "2.1"\n')
    assert capture_env(tmp_path).language_version == "1.13.4"
