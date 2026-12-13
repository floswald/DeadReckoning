"""
Shared console/ANSI helpers — no deps on the rest of the package.

Deliberately a leaf module: both cli.py (the full pipeline) and intake.py
(the pre-pipeline questionnaire, which must stay import-light since it runs
before DETECT/confidentiality checks) need the same `[DeadReckoning]` tag.
Pulling it from .cli would drag intake.py through orchestrator -> docker /
llm_dispatcher at import time; pulling it from here keeps intake.py cheap.
"""

from __future__ import annotations

import sys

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


def _prefix() -> str:
    """`[DeadReckoning]` tag — shared by the CLI banner, the intake
    questionnaire prompts, and demo/run_demo.py's act banners."""
    return _bold(_cyan("[DeadReckoning]"))
