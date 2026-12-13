"""Every demo script that calls show_file() must also define or import it."""

import importlib
import sys
from pathlib import Path

import pytest

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"
CALLERS = sorted(
    p.stem for p in DEMO_DIR.glob("run_demo*.py") if "show_file(" in p.read_text()
)


@pytest.mark.parametrize("name", CALLERS)
def test_show_file_is_available(name, monkeypatch):
    monkeypatch.setattr(sys, "path", [str(DEMO_DIR), *sys.path])
    assert callable(getattr(importlib.import_module(name), "show_file", None))
