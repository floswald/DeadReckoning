"""Docker generation / run for mixed-language projects."""

from __future__ import annotations

from pathlib import Path

from deadreckoning.docker import (
    _add_package_to_dockerfile,
    _build_run_command,
    _shell_command_for_script,
    generate_dockerfile,
)
from deadreckoning.models import EnvSpec, PackageSpec, PinMethod


def _pkg(n, v=None):
    return PackageSpec(name=n, version=v, pin_method=PinMethod.unknown)


def _julia_plus_r():
    r = EnvSpec(language="R", language_version="4.3.1", snapshot_date="2024-01-10",
                packages=[_pkg("dplyr")])
    return EnvSpec(language="Julia", language_version="1.10", packages=[_pkg("CSV"), _pkg("DataFrames")],
                   additional=[r])


def test_julia_and_r_in_one_image():
    df = generate_dockerfile(_julia_plus_r())
    assert df.count("FROM ") == 1
    assert df.startswith("FROM rocker/")          # R base: apt can add Julia
    assert "install.packages(" in df and '"dplyr"' in df
    assert "julialang-s3.julialang.org" in df      # Julia layered on
    assert 'Pkg.add(["CSV", "DataFrames"])' in df
    assert "COPY" not in df


def test_r_on_julia_base_not_used_when_r_absent():
    py = EnvSpec(language="Python", packages=[_pkg("pandas", "2.0")])
    jl = EnvSpec(language="Julia", additional=[py])
    df = generate_dockerfile(jl)
    assert df.startswith("FROM python:")
    assert "julialang-s3" in df


def test_julia_base_when_alone_unchanged():
    df = generate_dockerfile(EnvSpec(language="Julia", language_version="1.10"))
    assert df.startswith("FROM julia:1.10")


def test_stata_noted_not_layered():
    stata = EnvSpec(language="Stata")
    r = EnvSpec(language="R", additional=[stata])
    df = generate_dockerfile(r)
    assert "Stata is also used" in df or "NOTE: Stata" in df


def test_patchers_still_work_on_multi_dockerfile():
    df = generate_dockerfile(_julia_plus_r())
    assert '"ggplot2"' in _add_package_to_dockerfile("R", df, "ggplot2")
    assert '"JSON"' in _add_package_to_dockerfile("Julia", df, "JSON")


def test_interpreter_by_extension():
    assert _shell_command_for_script("code/clean.R") == "Rscript code/clean.R"
    assert _shell_command_for_script("code/combine.jl") == "julia code/combine.jl"
    assert _shell_command_for_script("a.py") == "python a.py"


def test_run_command_chains_scripts_each_with_own_interpreter():
    cmd = _build_run_command("img", Path("/p"), None, _julia_plus_r(), None,
                             scripts=["code/clean.R", "code/combine.jl"])
    assert cmd[-1] == "Rscript code/clean.R && julia code/combine.jl"


def test_julia_stdlibs_and_jlls_not_pkg_added():
    jl = EnvSpec(language="Julia", language_version="1.10",
                 packages=[_pkg("CSV"), _pkg("Dates"), _pkg("Zlib_jll"), _pkg("LinearAlgebra")])
    df = generate_dockerfile(jl)
    assert 'Pkg.add(["CSV"])' in df
    df2 = generate_dockerfile(EnvSpec(language="R", additional=[jl]))
    assert 'Pkg.add(["CSV"])' in df2
