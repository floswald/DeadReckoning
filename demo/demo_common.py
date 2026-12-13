"""Helpers shared by the demo scripts."""

from __future__ import annotations

from pathlib import Path


def deliver_on_halt(working_copy: Path, graph, env_spec, reason: str, qa=None):
    """Run DELIVER when a demo stops early, so every demo ends with an
    AGENT_README.md (and DELIVERY_REPORT.md) and says where it is.

    Nothing was verified on this path, so native_ok/container_ok stay False:
    the generated README reflects that.
    """
    from deadreckoning.deliver import run_deliver_step

    print(f"\n  stopped early: {reason} — writing the delivery files anyway")
    deliver = run_deliver_step(
        working_copy, graph, env_spec, qa=qa, native_ok=False, container_ok=False,
    )
    print(f"  AGENT_README.md:    {deliver.readme_path}")
    print(f"  DELIVERY_REPORT.md: {deliver.report_path}")
    return deliver


def show_file(path: Path, label: str | None = None) -> None:
    """Print a file's content, indented, under a [label] header. No-op if absent."""
    if not path.exists():
        return
    print(f"\n  [{label or path.name}]")
    for line in path.read_text().splitlines():
        print(f"    {line}")
