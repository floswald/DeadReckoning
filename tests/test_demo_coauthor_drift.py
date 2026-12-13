"""The coauthor-drift demo must find the drift via the reference folder named at intake."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

DEMO = Path(__file__).resolve().parent.parent / "demo" / "run_demo_coauthor_drift.py"

needs_toolchain = pytest.mark.skipif(
    not (shutil.which("Rscript") and shutil.which("julia")), reason="needs R and Julia"
)


@needs_toolchain
def test_reference_folder_from_intake_reveals_mismatch():
    result = subprocess.run(
        [sys.executable, str(DEMO), "--non-interactive", "--terse", "--skip-docker"],
        capture_output=True, text=True, timeout=600,
    )
    assert result.returncode == 0, result.stderr
    assert "1 exhibit(s) compared, 1 mismatch(es)" in result.stdout


def _docker_up() -> bool:
    return bool(shutil.which("docker")) and subprocess.run(
        ["docker", "info"], capture_output=True).returncode == 0


@needs_toolchain
@pytest.mark.skipif(not _docker_up(), reason="needs a running Docker daemon")
def test_docker_step_builds_one_image_with_both_languages():
    result = subprocess.run(
        [sys.executable, str(DEMO), "--non-interactive", "--terse"],
        capture_output=True, text=True, timeout=1800,
    )
    assert result.returncode == 0, result.stderr
    assert "languages in the image: Julia, R" in result.stdout
    assert "converged (build + run + validate): True" in result.stdout
