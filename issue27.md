# Implement #27 then #28: restricted mode without aborting, and a per-action approval gate for LLM-FIX

## Context

The "Restricted mode, concretely" slide in `slides/dead-reckoning.qmd` promises a graduated restricted-data behavior that doesn't exist: today, `confidentiality.check_restricted()` only scans filenames, and `orchestrator.run_pipeline()` aborts the entire pipeline the moment restricted data is confirmed (intake answer, or an unoverridden filename hit) — no working copy, nothing downstream runs. [#27](https://github.com/floswald/DeadReckoning/issues/27) replaces that abort with a pipeline that keeps running (GRAPH/CAPTURE/SCAN/RESOLVE/RUN/VALIDATE/Docker are all 100%-local already, restricted or not) but with every LLM call turned off unconditionally for the rest of that run — no scrubbing, no partial access, because a narrow tool schema today is not a guarantee against a more capable one tomorrow.

Separately, [#28](https://github.com/floswald/DeadReckoning/issues/28) addresses a gap found while discussing #27: LLM-FIX applies every proposed fix automatically today, with no approval step, bounded only by an arbitrary `max_iterations=5`/`max_stalls=3`. The fix: require per-action author approval (`y` → apply + continue, `n` → stop immediately and summarize what was applied so far), and drop the iteration cap as the thing that ends the loop — the author is the stopping condition now. Expanding the 4-tool restriction is explicitly out of scope for #28.

Implement #27 first (it changes `run_pipeline`'s control flow), then #28 (it changes `run_llm_fix_loop`'s internals) on top, on one branch, each with its own commit and tests, then one PR closing both issues.

## Part 1 — Issue #27

### 1a. Stop aborting; thread a restricted flag through instead

`src/deadreckoning/orchestrator.py` (~lines 141-183): replace both early-return blocks (intake-confirmed restricted, and unoverridden filename-heuristic hit) with: keep building `RestrictedStatus` exactly as today for the audit trail (`result.restricted`), but don't `return`. Fall through to the existing `shutil.copytree` + rest of the pipeline. `result.restricted.is_restricted` becomes the single source of truth for "LLM off" — no new boolean field needed, to avoid a flag that can drift out of sync with the status it mirrors.

The override-safe branch (author re-confirms a filename hit is a false positive) is unchanged — it already produces `is_restricted=False` and should keep proceeding normally with LLM enabled.

### 1b. Make both dispatchers unconditionally refuse when restricted

- `src/deadreckoning/llm_dispatcher.py` — `LLMDispatcher.__init__` gets a new `restricted: bool = False` param. First line of `next_fix`: `if self.restricted: return None` — before `_get_client()`, before any prompt is built. This reuses the exact code path already in place for "no `ANTHROPIC_API_KEY`" (`next_fix` returning `None` is already handled gracefully everywhere it's called), so no caller needs new branching logic.
- `src/deadreckoning/llm_gap_hints.py` — same shape: `GapHintDispatcher.__init__` gets `restricted: bool = False`; `propose_hint` returns `None` immediately if restricted, before `_build_prompt`/`_get_client`.

### 1c. Wire the flag at every construction site

- `orchestrator.run_pipeline`: pass `hint_dispatcher=GapHintDispatcher(restricted=result.restricted.is_restricted)` into `run_ask_step` (currently passes nothing, letting `ask.py` self-construct a real one — see `ask.py`'s `hint_dispatcher=None` docstring).
- `orchestrator.run_pipeline`: pass `dispatcher=LLMDispatcher(restricted=result.restricted.is_restricted)` into its own `run_llm_fix_loop` call (currently passes nothing).
- `src/deadreckoning/docker.py`: `run_docker_fix_loop` (~line 617) gets a new `restricted: bool = False` param; its internal `run_llm_fix_loop(...)` call (~line 682, currently self-constructs a default dispatcher) passes `dispatcher=LLMDispatcher(restricted=restricted)`.
- `orchestrator.run_pipeline`'s call to `run_docker_fix_loop` passes `restricted=result.restricted.is_restricted`.

This is belt-and-suspenders by construction: even if a future call site forgets to check `restricted_mode` before invoking a dispatcher, the dispatcher itself still refuses — matching the "short-circuit before either ever builds a prompt" requirement in #27.

### 1d. Local-only data-structure profiling step

New module `src/deadreckoning/data_profile.py`. New models in `src/deadreckoning/models.py`: `DataFileProfile` (path, exists_on_disk, row_count: Optional[int], columns: Optional[list[str]], note: Optional[str]) and `DataProfileResult` (profiles: list[DataFileProfile]). Function `profile_data_files(working_copy, graph) -> DataProfileResult` iterates `graph.data_files` (already populated by `build_graph` — see `models.DataFile`), and for each file on disk:

- `.csv`/`.tsv`: read the header row for column names (stdlib `csv` module), stream-count remaining rows without loading the file into memory. Never read/report any cell value.
- Anything else (`.dta`, `.xlsx`, `.rds`, `.parquet`, ...): record `note="structure not introspectable without an additional dependency (pandas/pyreadstat/etc.) — not added in this pass"` and leave `row_count`/`columns` as `None`. This is a deliberate v1 scope cut — the project has no `pandas`/`pyreadstat` dependency today (`pyproject.toml`: anthropic, networkx, pydantic, docker, pyyaml only), and adding one just for this is a bigger decision than #27 needs. Flag as a natural follow-up, not silently degrade.

Add a renderer (mirrors `provenance.render_data_exhibit_map`/`write_data_exhibit_map`) that writes `DATA-STRUCTURE-SUMMARY.md` into the working copy — row counts and column names only, explicitly labeled as never transmitted anywhere.

Wire into `orchestrator.run_pipeline` right after `result.graph = build_graph(working_copy)` (step 2), gated on `result.restricted.is_restricted` — this artifact only appears for restricted projects, since that's the only case where "local-only, never transmitted" is load-bearing. Store on `PipelineResult.data_profile: Optional[DataProfileResult] = None`.

### 1e. AGENT_REPORT / deliver note

`src/deadreckoning/deliver.py`'s `run_deliver_step` (or `fix_loop.append_fix_report`, whichever already writes to `AGENT_REPORT.md` at the right point) gets one added line when restricted: "Restricted mode: LLM-FIX and ASK hints were disabled for this run (confidential/restricted data detected). See `DATA-STRUCTURE-SUMMARY.md`."

### 1f. Tests (breaking changes expected and intended)

`tests/test_orchestrator.py` currently encodes the abort contract directly and must be rewritten, not just extended:
- `test_restricted_aborts_before_copy`, `test_restricted_working_copy_sentinel`, `test_restricted_original_untouched`, `test_intake_restricted_yes_aborts_before_copy_no_filename_trigger`, `test_filename_hit_without_override_still_aborts`, `test_filename_hit_override_unset_still_aborts` — replace the "no working copy / `result.error` set" assertions with "working copy created, pipeline runs through, `result.restricted.is_restricted` is True, `result.error` is only set if something *else* actually failed."
- Add: `test_restricted_pipeline_continues_and_profiles_data` (working copy + DATA-STRUCTURE-SUMMARY.md written), `test_restricted_native_failure_is_not_auto_fixed` (a script with a wrong path that a non-restricted run would LLM-FIX; for a restricted run it stays failed).

New tests:
- `tests/test_llm_dispatcher.py`: `test_restricted_dispatcher_never_calls_client` — construct `LLMDispatcher(restricted=True, client=<mock that raises if any method is called>)`, call `next_fix(...)`, assert `None` returned and the mock was never touched.
- `tests/test_llm_gap_hints.py`: same pattern for `GapHintDispatcher`.
- New `tests/test_data_profile.py`: profile a small fixture CSV with known cell values; assert row count/columns are correct in the result, and — critically — assert those specific known values do **not** appear anywhere in the rendered `DATA-STRUCTURE-SUMMARY.md` text.
- `tests/test_docker.py`: one test confirming `run_docker_fix_loop(restricted=True, ...)` never constructs a live-capable dispatcher (same mock-raises pattern).

## Part 2 — Issue #28 (on top of Part 1)

### 2a. Per-action approval callback

`src/deadreckoning/fix_loop.py`'s `run_llm_fix_loop` gets a new `approve_fn: Callable[[FixAction], bool] | None = None` param. Default (`None`) constructs the real interactive prompt: print the proposed `FixAction` (kind + what it would change) and `input("Apply this fix? [y/n]: ")`, parsed the same way `confidentiality.confirm_restricted_hit` already parses y/n (`raw in ("y", "yes", "true", "1")`) — reuse that parsing helper rather than re-implementing it.

Loop body: after `action = dispatcher.next_fix(...)` and before `apply_fix(...)`, call `approved = approve_fn(action)`. If not approved: stop immediately without applying that action, set a new `FixLoopResult.stopped_by_author: bool = True` and `FixLoopResult.rejected_action: Optional[FixAction] = None` (store the action that was rejected), and return — `append_fix_report` gets one added branch to print "stopped by author after N fix(es); next proposal rejected: `<kind>` on `<script>`."

### 2b. Drop the iteration cap as the stopping condition

Change `run_llm_fix_loop`'s `max_iterations: int = 5` to `max_iterations: Optional[int] = None` (unbounded by default; still overridable for tests that need a hard ceiling against a runaway mock). Replace the `for iteration in range(max_iterations): ... else: stalled-error` structure with a loop that keeps going until one of: dispatcher returns `None` (genuinely converged — unchanged), author rejects (new), or `max_iterations` is set and reached (kept only as an optional safety valve, no longer the expected way the loop ends). Drop the `else: result.error = f"Did not converge after {max_iterations} iterations"` branch's role as the normal outcome — it only fires if someone explicitly passed a finite cap and hit it.

`LLMDispatcher.max_stalls` is unaffected — it's already an internal "stop repeating yourself" signal inside `next_fix` (fingerprint dedup), which already surfaces as the dispatcher returning `None`, i.e. normal convergence. No change needed there per #28's own scope note.

### 2c. Thread the callback through the other call site

`docker.py`'s `run_docker_fix_loop` gets the same `approve_fn: Callable[[FixAction], bool] | None = None` param, passed straight through to its internal `run_llm_fix_loop(...)` call.

`orchestrator.run_pipeline` gets the same param, threaded to both call sites (its own `run_llm_fix_loop` call, and `run_docker_fix_loop`).

### 2d. CLI + demo compatibility

`cli.py`'s `p_run` subcommand gets a new flag, e.g. `--auto-approve-fixes` (default off — approval required by default, matching #28's intent), threaded into `run_pipeline(approve_fn=...)`. When not set and stdin is a TTY, the real interactive prompt runs; when set (or stdin isn't a TTY, mirroring the existing `confirm_restricted_hit`/"fail safe" pattern in `_collect_intake`), use an auto-approve stub.

The 3 demo scripts that call `run_llm_fix_loop` directly (`demo/run_demo.py`, `demo/run_demo_bus_locations.py`, `demo/run_demo_landuse.py`) and the docker-path tests need an explicit `approve_fn=lambda action: True` passed at their call sites to keep running unattended — matches how they already handle "no API key" gracefully today. (Making the *live-presented* demos prompt for a real y/n, in sync with their existing `--pause` flag, is a nice follow-up but not required for #28 — flagging it, not doing it here.)

### 2e. Tests

- `tests/test_fix_loop.py`: `test_rejected_action_stops_loop_without_applying` (approve_fn returns False on the first call; assert the action was never applied to the working copy, `stopped_by_author` is True, `rejected_action` matches), `test_approved_actions_apply_and_continue` (approve_fn always True; loop proceeds normally to convergence, matching today's behavior), `test_loop_runs_past_old_default_cap_when_approved` (feed a mock dispatcher that proposes more than 5 distinct fixes, all approved; assert it doesn't stop at 5 anymore).
- `tests/test_docker.py`: `run_docker_fix_loop` with a rejecting `approve_fn` stops without applying the fix.
- `tests/test_cli.py`: `--auto-approve-fixes` flag reaches `run_pipeline` as a working auto-approve callable.

## Branch / commits / PR

- Branch: `feat/restricted-mode-and-approval-gate` off `main`.
- Commit 1: Part 1 (#27) — dispatcher `restricted` flags, orchestrator control-flow change, `data_profile.py`, rewritten + new tests. Run `python3 -m pytest -m "not local and not llm"` green before moving on.
- Commit 2: Part 2 (#28) — approval gate, uncapped loop, CLI flag, demo call-site updates, new tests. Same test command green.
- One PR, body closing both `#27` and `#28`, summarizing both behavior changes and explicitly calling out the breaking test rewrites in `test_orchestrator.py` as intentional (old tests encoded the abort contract that #27 removes).

## Verification

- `python3 -m pytest -m "not local and not llm"` (CI's filter) green after each commit.
- Targeted: `python3 -m pytest tests/test_orchestrator.py tests/test_llm_dispatcher.py tests/test_llm_gap_hints.py tests/test_data_profile.py tests/test_fix_loop.py tests/test_docker.py tests/test_cli.py tests/test_confidentiality.py -v`.
- Manual sanity check: run `deadreckoning run` (or a demo script) against a fixture with a restricted-sounding filename (e.g. reuse `tests/test_orchestrator.py`'s `hmda_restricted.csv` pattern) and confirm: working copy is created, `DATA-STRUCTURE-SUMMARY.md` appears with row/column metadata only, no network call happens even if `ANTHROPIC_API_KEY` is set (verify by pointing `LLMDispatcher`'s client at a stub that raises on any call and confirming no exception surfaces).
- For #28: run a fixture that triggers at least 2 LLM-FIX proposals with a scripted `approve_fn` that returns `True` then `False`; confirm only the first fix landed on disk and `AGENT_REPORT.md` reports "stopped by author."
