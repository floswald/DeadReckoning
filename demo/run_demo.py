#!/usr/bin/env python3
"""
DeadReckoning presentation demo — toy_paper walkthrough.

Usage:
    STATA_LICENSE_PATH=/path/to/stata.lic python3 demo/run_demo.py
    python3 demo/run_demo.py --stata-image dataeditors/stata18_5-mp:2025-02-26 --stata-license /path/to/stata.lic
    python3 demo/run_demo.py --skip-docker   # acts 1-3 only, no Docker required
    python3 demo/run_demo.py --terse         # one-line-per-step output instead of full narration
    python3 demo/run_demo.py --pause         # wait for Enter before each step — for presenting live

Three acts:
  1. The author lies to the intake questionnaire (claims R-only, README backs it up).
  2. The pipeline reads the actual code and catches the lie + an undeclared data file.
  3. Full pipeline run, narrated step by step (same functions orchestrator.run_pipeline
     calls, just called directly here so each step can be explained as it happens):
     native Stata execution fails on a typo'd input path, Claude (live API call)
     diagnoses and fixes it, then — unless --skip-docker — Docker build/run against
     a pre-built private Stata image, license mounted at run time.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PROJECT = REPO_ROOT / "demo" / "toy_paper"

sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_common import deliver_on_halt  # noqa: E402
from deadreckoning._console import _prefix  # noqa: E402


_PAUSE = False  # set from --pause in main(); step() waits for Enter when True


def banner(title: str) -> None:
    print()
    print("=" * 72)
    print(f"{_prefix()} {title}")
    print("=" * 72)


def step(name: str, explanation: str) -> None:
    if _PAUSE:
        input("\n[press Enter for the next step] ")
    print(f"\n--- {name} " + "-" * max(0, 68 - len(name)))
    print(f"    {explanation}")


def show_file(path: Path, label: str | None = None) -> None:
    if not path.exists():
        return
    print(f"\n  [{label or path.name}]")
    for line in path.read_text().splitlines():
        print(f"    {line}")


def pause() -> None:
    input("\n[press Enter to continue] ")


def act1_intake_lie(interactive: bool, scripted: bool) -> "IntakeResult":  # noqa: F821
    from deadreckoning.intake import questionnaire

    banner("ACT 1 — The author fills out the intake questionnaire")
    print(f"README.md says: \"Requirements: R (tidyverse)\"")

    if scripted:
        # --non-interactive: no human at the keyboard, use canned answers
        # so the demo still runs end-to-end unattended (CI, recording checks).
        print("The author confirms that when asked (scripted, --non-interactive):\n")
        answers = {
            "restricted_data": "no",
            "languages_claimed": "R",
            "last_run_date": "",
            "data_roots": "data",
            "master_script": "",
        }
        for k, v in answers.items():
            print(f"  {k}: {v!r}")
        intake = questionnaire(answers=answers)
    else:
        print("You are the author now — this is the real intake questionnaire,")
        print("answered live at the keyboard. Play along with the README and")
        print("claim the project is R-only.\n")
        intake = questionnaire()  # real stdin — presenter types the answers live

    if interactive:
        pause()
    return intake


def act2_pipeline_catches_it(intake) -> None:
    from deadreckoning.ask import identify_questions
    from deadreckoning.graph import build_graph
    from deadreckoning.scan import scan_scripts
    from deadreckoning.provenance import trace_exhibit_inputs

    banner("ACT 2 — The pipeline reads the code and catches it")

    graph = build_graph(PROJECT)
    scan = scan_scripts(PROJECT)

    print("Data files actually read by code/analysis.do (per GRAPH step):")
    for df in graph.data_files:
        flag = "  <-- NOT in README" if df.path.name == "region_boost.csv" else ""
        print(f"  - {df.path}{flag}")

    questions = identify_questions(graph, None, scan=scan, intake=intake)
    print("\nContradiction(s) raised against the intake answers:")
    for q in questions:
        if q.gap_kind == "intake_contradiction":
            print(f"  [{q.gap_kind}] {q.question}")

    print("\nAnd it doesn't just spot the undeclared file — it traces exactly")
    print("which exhibit each data file feeds (the data availability statement,")
    print("written automatically):")
    mapping = trace_exhibit_inputs(graph)
    for exhibit, inputs in mapping.items():
        for data_path in inputs:
            flag = "  <-- undeclared in README" if data_path.name == "region_boost.csv" else ""
            print(f"  {data_path}  ->  {exhibit}{flag}")


def act3_full_pipeline(
    stata_image: str | None,
    stata_license: str | None,
    skip_docker: bool,
    intake=None,
    terse: bool = False,
    work_dir: Path | None = None,
) -> bool:
    """
    Narrates the same sequence orchestrator.run_pipeline() runs in one call —
    calling each real step function directly so it can be explained live,
    instead of hiding it all behind one black-box call.

    work_dir: if given, use this fixed directory as the working copy instead
    of a fresh random tempdir, and reuse it as-is if it already exists.
    This is what makes the ASK/QUESTIONS.md round trip demonstrable across
    two separate invocations — a random tempdir would lose the author's
    edited answers between runs (see --work-dir in main()).

    Returns True if this run halted waiting on author input (QUESTIONS.md),
    else False.
    """
    import shutil
    import tempfile

    from deadreckoning.ask import run_ask_step
    from deadreckoning.capture import capture_env
    from deadreckoning.clean import run_clean_step
    from deadreckoning.confidentiality import check_restricted
    from deadreckoning.deliver import run_deliver_step
    from deadreckoning.docker import run_docker_fix_loop
    from deadreckoning.fix_loop import append_fix_report, run_fix_loop, run_llm_fix_loop
    from deadreckoning.graph import build_graph
    from deadreckoning.provenance import render_data_exhibit_map, trace_exhibit_inputs, write_data_exhibit_map
    from deadreckoning.resolve import resolve_paths
    from deadreckoning.runner import run_natively, validate_outputs
    from deadreckoning.scan import scan_scripts

    master_script = "code/analysis.do"

    banner("ACT 3 — Full pipeline run, step by step" + ("" if skip_docker else " (+ Docker)"))

    # DETECT — the author's own intake answer is checked first (§4.1: ask
    # before opening anything takes priority over the filename heuristic),
    # then the filename-only scan as a secondary check (§4.2).
    if not terse:
        step("DETECT", "author's intake answer checked first, then filename-only scan — "
                        "before any file is opened")
    if intake is not None and intake.restricted_data:
        print("  restricted: True (author confirmed via intake questionnaire)")
        return False

    restricted = check_restricted(PROJECT)
    print(f"  restricted: {restricted.is_restricted}")
    if restricted.is_restricted:
        print(f"  reason: {restricted.reason}")
        return False

    if work_dir is not None:
        working_copy = work_dir.resolve()
        if working_copy.exists():
            print(f"  working copy: {working_copy}  (reusing — QUESTIONS.md answers, if any, are preserved)")
        else:
            working_copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(PROJECT, working_copy)
            print(f"  working copy: {working_copy}  (original project untouched)")
    else:
        tmpdir = Path(tempfile.mkdtemp(prefix="dr_"))
        working_copy = tmpdir / PROJECT.name
        shutil.copytree(PROJECT, working_copy)
        print(f"  working copy: {working_copy}  (original project untouched)")

    # Cache the intake answers inside the working copy so a later run can
    # resume at this exact path (via --work-dir) without re-prompting ACT 1
    # — see the matching read in main(). Written unconditionally: cheap,
    # and keeps the cache in sync if intake somehow differs from last time.
    if intake is not None:
        (working_copy / "_intake_demo_cache.json").write_text(intake.model_dump_json(indent=2))

    # GRAPH
    graph = build_graph(working_copy)
    if not terse:
        step("GRAPH", "parse paper.tex + scripts into exhibits / data files / gaps")
    print(f"  {len(graph.exhibits)} exhibit(s), {len(graph.data_files)} data file(s), {len(graph.gaps)} gap(s)")

    provenance = trace_exhibit_inputs(graph)
    write_data_exhibit_map(working_copy, render_data_exhibit_map(provenance))
    if not terse:
        print("  -> DATA-EXHIBIT-MAP.md written (data availability statement)")
        show_file(working_copy / "DATA-EXHIBIT-MAP.md")

    # CAPTURE
    env_spec = capture_env(working_copy)
    # stata_image cannot be inferred from disk (proprietary, no lockfile) — author-supplied
    if stata_image and env_spec.language.upper() == "STATA":
        env_spec.stata_image = stata_image
    if not terse:
        step("CAPTURE", "infer language/packages/pin-method from lockfiles or static scan")
    print(f"  language={env_spec.language}  versions_on_disk={env_spec.recorded_versions}/{len(env_spec.packages)}  "
          f"packages={[p.name for p in env_spec.packages] or '(none pinned)'}")

    # SCAN
    scan = scan_scripts(working_copy)
    if not terse:
        step("SCAN", "extract external paths / package refs / secrets from every script")
    print(f"  {len(scan.external_paths)} external path(s), {len(scan.used_packages)} package ref(s)")
    for ep in scan.external_paths:
        print(f"    {ep.script}:{ep.line}  ({ep.kind}): {ep.raw}")

    # RESOLVE
    resolve = resolve_paths(working_copy, scan)
    if not terse:
        step("RESOLVE", "rewrite external/absolute paths to project-relative ones")
    print(f"  {resolve.rewrite_count} path rewrite(s)")
    for rw in resolve.rewrites:
        print(f"    {rw.original}\n      -> {rw.rewritten}")

    # here::here() adoption (R) introduces a new dependency CAPTURE never saw
    # (it ran before this rewrite) — add it back so Docker installs it too.
    if (resolve.here_adoptions > 0 and env_spec.language.upper() == "R"
            and not any(p.name == "here" for p in env_spec.packages)):
        from deadreckoning.models import PackageSpec, PinMethod
        env_spec.packages.append(PackageSpec(name="here", pin_method=PinMethod.unknown))
        print(f"  (+ 'here' added to packages — introduced by RESOLVE's here::here() rewrite)")

    # ASK
    qa, needs_input, graph, env_spec = run_ask_step(working_copy, graph, env_spec, scan, intake=intake)
    if not terse:
        step("ASK", "surface gaps/contradictions that need the author, before spending compute")
    print(f"  {len(qa.questions)} question(s) raised; author input required: {needs_input}")
    if needs_input:
        print("  -> QUESTIONS.md written; pipeline would halt here for a real package")
        deliver_on_halt(working_copy, graph, env_spec, "ASK needs author input", qa=qa)
        return True

    # FIX (deterministic)
    fix_result, graph = run_fix_loop(working_copy, graph, env_spec)
    append_fix_report(working_copy, fix_result)
    if not terse:
        step("FIX (deterministic)", "no-LLM fixes only, e.g. a script writing to the wrong output path")
    print(f"  {fix_result.iterations} iteration(s), {len(fix_result.fixes_applied)} fix(es) applied")
    for fa in fix_result.fixes_applied:
        print(f"    {fa.kind}: {fa.script}  {fa.old_path} -> {fa.new_path}")

    # RUN (native)
    native_run = run_natively(working_copy, master_script=master_script)
    if not terse:
        step("RUN (native)", "actually execute the master script, unmodified sandbox aside")
    print(f"  {'OK' if native_run.success else 'FAILED'}")

    if not native_run.success:
        if not terse:
            print(f"\n  stderr / log excerpt:\n" + "\n".join(f"    {l}" for l in native_run.stderr.strip().splitlines()))

        has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
        if not terse:
            step("FIX (LLM)", "native run failed and no deterministic fix applies — "
                              "hand the stderr + a directory listing to Claude")
        print(f"  dispatching to Claude ({'live call' if has_key else 'no API key, skipped'})")

        llm_result, graph = run_llm_fix_loop(
            working_copy, graph, env_spec,
            master_script=master_script,
            initial_stderr=native_run.stderr,
            approve_fn=lambda action: True,
        )
        append_fix_report(working_copy, llm_result)
        print(f"  {llm_result.iterations} iteration(s), converged={llm_result.converged}")
        for line in llm_result.llm_reasoning:
            print(f"\n  [model reasoning] {line}")
        for fa in llm_result.fixes_applied:
            print(f"\n  -> applied: {fa.kind}  {fa.script}  {fa.old_path or fa.package_name} -> "
                  f"{fa.new_path or fa.package_version}")

        native_run = run_natively(working_copy, master_script=master_script)
        print(f"\n  re-run after LLM fix: {'OK' if native_run.success else 'still failing'}")

        if not native_run.success:
            print("\nPipeline error: native run failed even after LLM fix loop")
            deliver_on_halt(working_copy, graph, env_spec, "native run failed even after LLM fix loop", qa=qa)
            return False

    # VALIDATE (native)
    validation = validate_outputs(working_copy, graph)
    if not terse:
        step("VALIDATE (native)", "check every exhibit the script claims to produce actually landed on disk")
    print(f"  present: {validation.present}")
    if validation.missing:
        print(f"  missing: {validation.missing}")

    # CLEAN
    clean, needs_review = run_clean_step(working_copy, graph)
    if not terse:
        step("CLEAN", "BFS from exhibits back through scripts to flag files nothing reaches (orphans)")
    print(f"  {len(clean.orphans)} orphan(s){' — CLEANUP.md written' if needs_review else ''}")

    # DELIVER
    deliver = run_deliver_step(
        working_copy, graph, env_spec,
        clean=clean,
        native_ok=native_run.success,
        container_ok=False,
    )
    if not terse:
        step("DELIVER", "write AGENT_README.md + DELIVERY_REPORT.md — the author's own "
                        "README.md, if any, is never touched")
    print(f"  wrote {deliver.readme_path.name}, {deliver.report_path.name}")
    print(f"  AGENT_README.md:    {deliver.readme_path}")
    print(f"  DELIVERY_REPORT.md: {deliver.report_path}")
    if not terse:
        show_file(deliver.readme_path, label="AGENT_README.md (generated)")

    if skip_docker:
        return False

    # DOCKER
    if not terse:
        step("DOCKER (GENERATE + BUILD + RUN, auto-fix loop)",
             "generate a Dockerfile, build it, run the master script inside, "
             "and if that fails, dispatch to Claude again — same fix loop, containerized")
    image_tag = f"deadreckoning-{PROJECT.name}:latest"
    print(f"  image tag: {image_tag}")
    docker_fix = run_docker_fix_loop(
        working_copy, graph, env_spec,
        image_tag=image_tag,
        master_script=master_script,
        stata_license=Path(stata_license) if stata_license else None,
    )
    if docker_fix.final_build is not None:
        if not terse:
            print(f"\n  Dockerfile:\n" + "\n".join(f"    {l}" for l in docker_fix.final_build.dockerfile_text.splitlines()))
        print(f"  build success: {docker_fix.final_build.success}")
    print(f"  converged (build + run + validate): {docker_fix.converged}")
    if docker_fix.error:
        print(f"  error: {docker_fix.error}")

    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the DeadReckoning presentation demo.")
    parser.add_argument("--stata-image", default="dataeditors/stata18_5-mp:2025-02-26",
                         help="Pre-built private Stata Docker image tag")
    parser.add_argument("--stata-license", default=os.environ.get("STATA_LICENSE_PATH"),
                         help="Host path to stata.lic (default: $STATA_LICENSE_PATH)")
    parser.add_argument("--skip-docker", action="store_true",
                         help="Run acts 1-3 without Docker (native execution only)")
    parser.add_argument("--non-interactive", action="store_true",
                         help="Don't pause between acts (for a scripted/recorded run)")
    parser.add_argument("--terse", action="store_true",
                         help="One-line-per-step output instead of full step-by-step narration")
    parser.add_argument("--pause", action="store_true",
                         help="Wait for Enter before each pipeline step (in addition to the "
                              "existing between-act pauses) — for presenting live")
    parser.add_argument("--work-dir", metavar="PATH",
                         help="Use this fixed directory as the working copy instead of a "
                              "fresh random tempdir. Run once to get QUESTIONS.md written "
                              "here and the pipeline halted; edit the '> Answer:' lines; "
                              "run again with the same --work-dir to see ASK read those "
                              "answers and the pipeline continue past FIX/RUN/LLM-FIX. "
                              "Intake answers (paper/code/data locations, etc.) from the "
                              "first run are cached next to --work-dir and reused — you "
                              "won't be asked them again on the second run.")
    args = parser.parse_args()

    global _PAUSE
    _PAUSE = args.pause

    if not args.skip_docker and not args.stata_license:
        print("No Stata license path given (set --stata-license or $STATA_LICENSE_PATH).")
        print("Falling back to --skip-docker for this run.\n")
        args.skip_docker = True

    work_dir = Path(args.work_dir) if args.work_dir else None
    # Cached *inside* work_dir once it exists (written by act3, below) —
    # not keyed on whether --work-dir was passed on the run that created
    # it. That way pointing --work-dir at a tempdir path printed by an
    # earlier plain (no --work-dir) run still finds the cache: resuming
    # only requires that work_dir already exists and holds this file, not
    # that it was created via --work-dir in the first place.
    intake_cache = work_dir / "_intake_demo_cache.json" if work_dir else None

    if intake_cache is not None and intake_cache.exists():
        from deadreckoning.models import IntakeResult
        intake = IntakeResult.model_validate_json(intake_cache.read_text())
        print(f">>> Reusing intake answers from {intake_cache} (answered on an earlier run)")
    else:
        intake = act1_intake_lie(interactive=not args.non_interactive, scripted=args.non_interactive)
    act2_pipeline_catches_it(intake)
    if not args.non_interactive:
        pause()
    halted_for_input = act3_full_pipeline(args.stata_image, args.stata_license, args.skip_docker,
                                           intake=intake, terse=args.terse, work_dir=work_dir)

    if work_dir is not None and halted_for_input:
        print(f"\n>>> Edit the '> Answer:' lines in {work_dir / 'QUESTIONS.md'},")
        print(f">>> then run this exact command again to see ASK read them back:")
        print(f"    uv run python3 {Path(__file__).name} --work-dir {args.work_dir} "
              f"{'--non-interactive ' if args.non_interactive else ''}"
              f"{'--skip-docker ' if args.skip_docker else ''}{'--terse' if args.terse else ''}")


if __name__ == "__main__":
    main()
