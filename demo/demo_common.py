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


# What the demo "author" says per question kind. Blocking path questions only
# need a non-empty answer to unblock ASK; the answers are deliberately honest
# but do NOT hand over the fix, so any LLM act still has real work to do.
AUTHOR_ANSWERS = {
    "intake_contradiction": "Yes - the .do files are needed; I forgot to list Stata.",
    "proprietary_license": "Yes, Stata SE on this machine.",
    "env_last_run_date": "March 2024",
    "input_missing_from_disk": "Not sure of the exact path - that file may have been renamed or moved.",
    "exhibit_no_source_script": "Not sure which script makes it - please check the code folder.",
    "exhibit_missing_from_disk": "Not sure - it may need to be regenerated.",
    "exhibit_copied_but_no_source_script": "Not sure which script made the copy.",
    "compiled_language_no_build_script": "make",
    "external_data_missing": "Not sure - ask me if it blocks the run.",
}
_DEFAULT_ANSWER = "No further information."


def answer_as_author(working_copy: Path, qa, rerun, answers: dict | None = None):
    """Play the author: fill in QUESTIONS.md, then re-run ASK with the answers.

    Mirrors what a real author does between runs (open QUESTIONS.md, fill the
    `> Answer:` lines, re-run), so the demo carries on to FIX/RUN/DELIVER
    instead of stopping at ASK. `rerun` is a zero-arg callable that repeats
    the demo's own run_ask_step call and returns its 4-tuple.
    """
    table = {**AUTHOR_ANSWERS, **(answers or {})}
    path = working_copy / "QUESTIONS.md"
    chosen = [table.get(q.gap_kind, _DEFAULT_ANSWER) for q in qa.questions]

    print("\n  The author opens QUESTIONS.md and answers:")
    for q, ans in zip(qa.questions, chosen):
        print(f"    [{q.gap_kind}] -> {ans}")

    it = iter(chosen)
    lines = [
        f"> Answer: {next(it, '')}" if line.startswith("> Answer:") else line
        for line in path.read_text().splitlines()
    ]
    path.write_text("\n".join(lines) + "\n")
    return rerun()
