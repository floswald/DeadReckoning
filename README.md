# DeadReckoning

[![CI](https://github.com/floswald/DeadReckoning/actions/workflows/ci.yml/badge.svg)](https://github.com/floswald/DeadReckoning/actions/workflows/ci.yml)

> **Dead reckoning** *(navigation)*: the process of estimating one's current position based on a previously known position, then accounting for speed, direction, and elapsed time — without access to external reference points such as GPS. Accurate fixes require cross-referencing multiple imperfect signals. The further you have drifted from the last known position, the harder the reckoning.

**What it's for:** you're an economics (or other empirical) researcher, your paper just got accepted, and the journal wants a replication package. You try to rerun everything and it doesn't work anymore — moved files, changed package versions, a figure nobody remembers how to regenerate. DeadReckoning reads your project, asks you the handful of things it genuinely can't figure out on its own, fixes what it can (including using an LLM to diagnose and repair a broken run), and hands you back a working replication package plus a Docker setup for submission.

![](img/picture.png)

---

## Installation

Requires Python 3.11+, [`uv`](https://docs.astral.sh/uv/), and `git`. Not yet on PyPI — install from source:

```bash
git clone https://github.com/floswald/DeadReckoning.git
cd DeadReckoning
uv sync --extra dev
```

This creates a `.venv` and installs the package plus dev dependencies from `uv.lock`. Run the CLI with `uv run`:

```bash
uv run deadreckoning run /path/to/your/project
```

**Optional, depending on what your project needs:**

- `ANTHROPIC_API_KEY` set in your environment — enables the automated fix loop (an LLM diagnoses and repairs a run that fails natively; without it, that step is silently skipped and you're on your own for that failure).
- Docker Desktop (or another Docker daemon) — only needed for the containerization steps at the end of the pipeline; everything up to a working native replication package runs without it.
- Stata / MATLAB installed locally, if your project uses them — DeadReckoning detects and drives them, but can't install them for you (proprietary, license-locked).

## Quick start

```bash
uv run deadreckoning run /path/to/your/project
```

This is the main command:

1. Asks you a short intake questionnaire first — including, up front, whether any of your data is confidential or restricted. If it is, the run continues entirely locally with every LLM call switched off (see [§4](SPECS.md#4-confidentiality-and-restricted-data)).
2. Makes a full copy of your project to work in — **your original files are never touched.**
3. Reads your paper's `.tex` source, traces every figure/table back to the script and data that produce it, and flags anything that doesn't trace cleanly.
4. Tries to actually run your code natively, fixes what it can (including handing a real failure to an LLM to diagnose, if `ANTHROPIC_API_KEY` is set — every proposed fix is shown to you for a y/n approval first, and nothing is sent to the LLM for restricted-data projects), and reports what worked.
5. Optionally builds and validates a Docker image on top, once the native run passes. Projects that mix languages (e.g. R cleaning scripts + a Julia analysis) get one image carrying all of them.
6. Writes the delivery files (`AGENT_README.md`, `DELIVERY_REPORT.md`, a `.zip`), with or without Docker.

Useful flags:
- `--skip-docker` / `--no-skip-docker` — Docker is skipped by default; enable it once your native run passes.
- `--answers-file answers.json` — supply the intake questionnaire's answers non-interactively (for scripted/CI use).
- `--skip-intake` — bypass the questionnaire entirely; relies only on filename-based restricted-data detection.
- `--auto-approve-fixes` — apply every LLM-FIX proposal without the per-action y/n prompt (also the behavior when stdin is not a terminal).
- `--restricted-override {yes,no}` — answer the "is this filename-flagged file really restricted?" re-ask non-interactively.
- `--master-script SCRIPT`, `--stata-image IMAGE`, `--stata-license PATH` — override the detected entry script; supply a private Stata base image / license file for Docker.
- `--stop-after STEP` — halt right after the named step (see pipeline steps below); useful for inspecting intermediate state one step at a time.
- `--json` — machine-readable output.

### Pipeline steps

```
INTAKE → DETECT → GRAPH (+ COMPILE-CHECK, DATA-EXHIBIT-MAP, DATA-PROFILE) → CAPTURE → SCAN → RESOLVE → ASK → FIX → LLM-FIX
  → RUN (native) → VALIDATE (native) → CLEAN → RNG-CHECK → MIXED-LANGUAGE-CHECK → SORT-CHECK → FIDELITY
  → GENERATE → BUILD (docker) → VALIDATE (docker) → DELIVER
```

| Step | What it does | Blocking? | Output file |
|------|--------------|-----------|--------------|
| **INTAKE** | Short questionnaire: restricted data? where's the paper, code, data, reference exhibits? | No (every answer but the first is optional) | — |
| **DETECT** | Filename-only restricted-data check, before any file is opened | No — a hit switches the run into restricted mode (LLM off), it no longer aborts | — |
| **GRAPH** | Parse `paper.tex` + scripts into exhibits / data files / gaps | Partially (some gap kinds feed a blocking ASK question) | — (feeds `DATA-EXHIBIT-MAP.md`, written separately) |
| **CAPTURE** | Find every language and its packages, and read package versions from lockfiles where they exist | No | — |
| **SCAN** | Extract external paths, secrets, and package refs from every script | No | — |
| **RESOLVE** | Rewrite external/absolute paths to project-relative ones | No | — |
| **ASK** | Surface gaps that need the author (with an optional, labeled LLM hint on some questions) | Yes, for 5 specific gap kinds (see below) | `QUESTIONS.md` |
| **FIX (deterministic)** | Apply the one fix it can make without an LLM | No | fix report in `AGENT_REPORT.md` |
| **LLM-FIX** | Claude proposes a fix from a real stderr; you approve each one | No (only engages after a real failure; never runs for restricted data) | `AGENT_REPORT.md` |
| **RUN (native)** | Execute the master script | — | — |
| **VALIDATE (native)** | Check every exhibit exists on disk | — | — |
| **CLEAN** | Flag files unreachable from any exhibit | No | `CLEANUP.md` |
| **RNG-CHECK** | Flag an unseeded stochastic call | No | `RNG-WARNINGS.md` |
| **MIXED-LANGUAGE-CHECK** | Flag Rcpp/Cython/MEX with no declared build step | No | `MIXED-LANGUAGE-WARNINGS.md` |
| **SORT-CHECK** | Flag a nondeterministic Stata sort feeding a tie-sensitive op | No | `SORT-WARNINGS.md` |
| **FIDELITY** | Content-hash regenerated exhibits against author-supplied reference exhibits; localize a mismatch | No — but only runs at all if `reference_exhibit_dirs` was given at intake | `FIDELITY-REPORT.md` (written whenever it runs, clean pass or not) |
| **COMPILE-CHECK** *(runs right after GRAPH)* | Standalone Fortran/C/C++ source with no build script | Yes | — (feeds a blocking ASK question) |
| **DATA-EXHIBIT-MAP** *(right after GRAPH)* | Trace each exhibit back to its raw inputs | No | `DATA-EXHIBIT-MAP.md` |
| **DATA-PROFILE** *(right after GRAPH; restricted data only)* | Local-only row counts + column names of data files, never cell values | No | `DATA-STRUCTURE-SUMMARY.md` |
| **GENERATE** | Write the Dockerfile — one image with every R/Python/Julia language found (skipped by default) | — | `Dockerfile`, `.dockerignore` |
| **BUILD (docker)** | Build the image | — | — |
| **VALIDATE (docker)** | Re-run and validate inside the container | — | — |
| **DELIVER** | Write the final README + report + zip (runs whether or not Docker was used) | — | `AGENT_README.md`, `DELIVERY_REPORT.md`, `.zip` |

Each of these is explained in full below — exact mechanism, what it will and won't catch, and a worked example. If you just want to run the tool, the table above is enough; read on if you want to know precisely what each check is doing before you trust it.

`--stop-after` currently accepts `detect`, `graph`, `capture`, `scan`, `resolve`, `ask`, `fix`, `llm-fix`, `run`, or `validate` — CLEAN onward aren't individually stoppable yet.

### Tool reference

#### INTAKE — `intake.py`

A fixed, ordered CLI questionnaire asked before anything else (the full list is in [SPECS §3](SPECS.md#3-minimum-requirements-what-the-author-must-provide)). The first question — is any of this data confidential, restricted, or under a DUA/IRB/NDA — is mandatory; every other answer is optional and falls back to auto-detection. Notable answers that later steps use: `reference_exhibit_dirs` (FIDELITY's reference — absolute, or relative to your project folder), `master_script`, `data_roots`, `last_run_date` (CAPTURE's snapshot date fallback). `--answers-file` supplies them from JSON; `--skip-intake` skips the questionnaire.

- **Blocking:** no.

#### DETECT — `confidentiality.py`

The first thing that runs, before any file is opened or any copy made. Pure filename/stem matching — it never reads file contents. Two regex sets: a literal-substring list (`restricted`, `confidential`, `nda`, `hipaa`, `pii`, `microdata`, `census`, `irs`, `hmda`, `nlsy`, `psid`, `sipp`, `acs_pums`, …) and a contextual pattern for the word "admin" (`admin(?:istrative)?[_-]?(?:data|records?|microdata|panel)`) so a bare "admin" in a filename doesn't false-positive. Code/doc/output extensions (`.R`, `.py`, `.tex`, `.pdf`, …) are excluded from matching entirely — this is deliberately conservative to avoid false positives on things like a citation file.

- **Blocking:** no — **restricted mode, not an abort.** A hit (or a "yes" at intake) marks the run restricted: the pipeline still copies the project and runs everything local (GRAPH, CAPTURE, SCAN, RESOLVE, RUN, VALIDATE, Docker), but LLM-FIX and ASK's hints are switched off unconditionally for the whole run, DATA-PROFILE writes `DATA-STRUCTURE-SUMMARY.md`, and `AGENT_REPORT.md` records that restricted mode was on. A filename hit is only a lead: unless you confirm at a re-ask that it is a false positive (`--restricted-override no`), the run stays restricted. `deadreckoning check`/`graph` still stop at an unconfirmed hit.
- **Example:** `census_microdata_2019.dta` → flagged (`microdata` substring). `census_add_toutain.Rd` → not flagged (`.Rd` is an excluded extension), even though "census" appears in the name.

#### GRAPH — `graph.py`

The largest module in the codebase, and the one everything else depends on. No AST, no LLM — pure regex, but a lot of it. It reads `paper.tex` for every `\includegraphics`/`\input`/`\include`/`\lstinputlisting`/`\includesvg` (and a handful of data-table macros), expanding any `\newcommand`/`\def` aliases first, to build the authoritative **exhibit list**. For each exhibit path, it tries to find the script that writes it, in three tiers:

1. **Exact match** — some script's extracted write-call (`ggsave(...)`, `graph export ...`, `save ...dta`, `to_csv(...)`, etc. — one regex family per language) writes to that exact path.
2. **Basename match** — no exact match, but some script writes a file with the same name in a different directory → flagged as `script_writes_wrong_path` (this is the one gap FIX can repair deterministically, below).
3. **Copy/rename trace** — still nothing, but a `cp`/`shutil.copy`/Stata `copy`/`file.rename` call anywhere connects an existing write to the exhibit path one or more hops upstream.

Data-file *reads* (`read.csv`, `use`/`import delimited`, `read_csv`, `CSV.read`, …) are extracted the same way and linked to whichever script's write-call produced them, which is what populates `DataFile.produced_by`. `script_order` (used by RNG-CHECK and by the demos' native-run loop) is a topological sort over those producer→consumer edges — not alphabetical, and not the order scripts appear in the paper.

- **Blocking:** four gap kinds here are blocking (`exhibit_no_source_script`, `exhibit_missing_from_disk`, `exhibit_copied_but_no_source_script`, `input_missing_from_disk`); inline hand-typed tables/numbers in the `.tex` are flagged but non-blocking.
- **Example:** `code/stata/prep.do` contains `save "data/x.dta", replace` → `DataFile(path=data/x.dta, produced_by=code/stata/prep.do)`. If `paper.tex` has `\input{output/Table1.tex}` and some script instead writes `output/table1.tex` (case mismatch), tier 2 catches it as `script_writes_wrong_path` — a gap FIX can rewrite automatically, no author input needed.

#### CAPTURE — `capture.py`

A lockfile-priority cascade, not inference-first: `renv.lock` → `Manifest.toml`/`Project.toml` → `environment.yml` → `requirements.txt` → `pyproject.toml` → (no lockfile, `.do` files present) `capture_stata_env()`, which gets the version by running `stata --version` against whatever binary `detect_stata()` finds on `PATH`, and the package list by statically scanning `.do` files for `ssc install`/`net install` lines (no live query of installed ado-files) → extension-based guess as a last resort. Every detector runs, not just the first match (`capture_all_envs()`): a project with `Manifest.toml` *and* `clean.R` reports Julia **and** R. The first match in the order above is the *primary* `EnvSpec`; the others hang off `EnvSpec.additional` (`EnvSpec.languages` lists them all), each with its own pin method. Julia's version is read from the Manifest's `julia_version`. There is no confidence score. The language is known from file extensions and lockfiles. What CAPTURE reports is the fact that matters for rebuilding the environment: where versions came from (`pin_method`) and how many packages have a version written on disk (`EnvSpec.recorded_versions`). A `requirements.txt` / `pyproject.toml` bound such as `numpy>=1.2` is currently stored as version `1.2`, so that count includes bounds, not only exact pins.

- **Blocking:** no. When no package version is recorded on disk (`recorded_versions == 0`), ASK raises the "when did you last run this?" question, unless intake already gave a date.
- **Example (mixed):** `demo/coauthor_drift` → `languages found: Julia, R`. Julia's versions come from its `Manifest.toml`. R has no lockfile, so no R versions are recorded and only a file date is available.
- **Example:** a project with `renv.lock` → exact pinned R package versions, no question asked. A Stata-only project → Stata has no lockfile standard, so no versions are recorded (`ssc install` lines carry none) → ASK raises `env_last_run_date`.

#### SCAN — `scan.py`

Per-language regex scanners pulling three things out of every script: external paths (absolute Unix/Windows paths, classified by substring — Dropbox, OneDrive, Google Drive, iCloud, network share, HPC scratch, URL), secrets (filenames containing `secret`/`token`/`credential`/`password`, or extensions `.env`/`.pem`/`.key`), and package references. Pure extraction — zero side effects, nothing is rewritten here.

- **Blocking:** no.
- **Example:** `read.csv("/Users/jane/Dropbox/paper/data/x.csv")` → one external path, kind `"dropbox"`. A file named `.env` anywhere in the project → flagged as a secret, later excluded from the Docker build context.

#### RESOLVE — `resolve.py`

For every external path SCAN found, computes a project-relative target and does a literal find-and-replace of the exact quoted string in every script that uses it. Optionally "adopts" a language-idiomatic path helper afterward (R's `here::here()`, Python's `pathlib`, Julia's `@__DIR__`, MATLAB's `fullfile()`) as a separate, opt-in rewrite.

- **Blocking:** no. Mutates scripts directly in the working copy; records a before/after pair per rewrite.
- **Example:** `read.csv("/Users/jane/Dropbox/paper/data/x.csv")` → rewritten to `read.csv("data/x.csv")`.

#### ASK — `ask.py`

A dict-driven map from `GapKind` to a question — no LLM anywhere in this step. Five gap kinds block the pipeline until answered: `exhibit_no_source_script`, `exhibit_missing_from_disk`, `exhibit_copied_but_no_source_script`, `input_missing_from_disk`, and `compiled_language_no_build_script`. Everything else (inline tables/statistics, the Stata/MATLAB license question, the "when did you last run this" question raised when no package versions are recorded on disk) is surfaced but doesn't halt anything.

Some questions (an exhibit GRAPH could not trace) can carry a short, clearly labeled **hint** from `llm_gap_hints.py`: at most 3 sentences naming a plausible producing file, with a stated confidence — a lead to confirm, never an answer, and it never changes the graph or any file. The hint is skipped when there is no `ANTHROPIC_API_KEY` and unconditionally for restricted-data runs.

- **Blocking:** yes, for the five kinds above — writes `QUESTIONS.md` and sets `needs_author_input=True`.
- **Example:** a Fortran file with no Makefile anywhere → `compiled_language_no_build_script` → blocks, asks for the exact compile command (expects a path/command-shaped answer, not free text).

#### FIX (deterministic) — `fix_loop.py`

Exactly **one** fix kind exists here: `script_writes_wrong_path` → `fix_write_path`, a literal quoted-string replace of the script's wrong output path with the one `.tex` actually expects — the same mechanism class as RESOLVE's rewrites, just targeting GRAPH's tier-2 gap instead of an external path. Two other `FixAction` kinds (`rewrite_path`, `add_missing_script_output`) exist in the schema but are only ever produced by the LLM dispatcher below, never by this deterministic one.

**Paths built at runtime are never rewritten.** GRAPH's regexes see only the literal piece of a write call. So `ggsave(file.path(outdir, "fig1.pdf"))`, `graph export "$figs/fig1.pdf"`, `savefig(f"{OUT}/fig1.pdf")` or `savefig(p, OUT * "/fig1.pdf")` can all look like "writes `fig1.pdf` to the wrong folder", even when the script is already correct. Before replacing, `fix_write_path` checks (`is_safe_literal_rewrite`) that every quoted occurrence of the old path is a complete argument of a known write call (`ggsave`, `savefig`, `saveas`, `write_csv`, …; for Stata, directly after `graph export` / `using` / `save`). It refuses when the literal:
- contains `$`, a backtick, `{}` or `%`;
- has a string prefix (`f""`, `r""`, `raw""`);
- is joined to anything by an operator;
- sits inside a path builder (`file.path`, `here`, `paste0`, `sprintf`, `os.path.join`, `Path`, `joinpath`, `fullfile`, …) or an unknown custom wrapper.

The check is an allowlist, so anything it doesn't recognise is refused. A refused fix leaves the script untouched and the `script_writes_wrong_path` gap open (it doesn't block the run), and `AGENT_REPORT.md` lists it under "Not applied". The loop then moves on to the next gap. `max_iterations` (10) counts applied fixes only.

LLM-FIX is guarded too. Wrong-path gaps on runtime-built writes are left out of what the LLM sees. Its `rewrite_path` action refuses a string that is a fragment of a built path (template characters, string prefix, operator, or inside a path builder), but still rewrites plain reads and assignments. An approved fix that can't be applied stops the loop as *not* converged rather than reporting success.

- **Blocking:** no — this step is the fix, not a gate.
- **Example:** script writes `output/table1.tex`; `.tex` expects `output/Table1.tex` → one `fix_write_path` action, string-replaced in the script, no author input and no LLM call needed.

#### LLM-FIX — `llm_dispatcher.py`

The only step that calls a live LLM, and only when the deterministic dispatcher has converged with gaps still open, or a native run actually failed. Uses `claude-sonnet-4-6` by default, escalating to `claude-opus-4-8` after 2 stalled/repeated proposals, and the dispatcher stops proposing after 3 stalls total. **Every proposal is shown to you and applied only on `y`** (`n` stops the loop immediately; `--auto-approve-fixes`, or no terminal, approves automatically). There is **no iteration cap** on the native loop — you (or the stall limit, or a passing run) end it. The Docker loop is capped at 5 rounds. For restricted-data runs the dispatcher refuses before building any prompt, so this step never calls the API. Each call is scoped tightly: the open-gaps list, a flat file listing of the working copy (max 200 entries), the last 2000 characters of stderr, and the list of fixes already tried (so it doesn't repeat itself) — not the whole project. It can propose exactly one of four actions per call: `install_package`, `rewrite_path`, `fix_write_path`, `add_missing_script_output`; only the first tool call in its response is used, any others are discarded.

- **Blocking:** no — only engages after a real failure, doesn't gate anything on its own. Needs `ANTHROPIC_API_KEY`; without it, this step is a no-op.
- **Example:** a Stata run fails with `file survey_data.csv not found`; the dispatcher sends that stderr plus a directory listing; the model notices `survey.csv` actually exists and proposes `rewrite_path(script, "survey_data.csv", "survey.csv")`.

#### RUN (native) — `runner.py`

Plain `subprocess` dispatch by file extension: `.R`/`.r` → Rscript, `.do` → Stata (via `stata.py`, which locates the binary and parses the log), `.jl` → julia, `.py` → python, `.m` → MATLAB, `.sh` → bash. Fortran/C/C++ can't be "run" this way — they use the `compile_command` ASK's blocking question collected from the author.

- **Example:** `run_natively(working_copy, master_script="code/simulate.R")` shells out to `Rscript code/simulate.R` and captures stdout/stderr/exit code.

#### VALIDATE (native) — `runner.py`

**Existence only.** For every exhibit with a known source script, checks `Path.exists()`. That's the entire mechanism — it does not open the file, does not check its size, does not look at its content in any way. A script that writes garbage, or writes nothing new because the file already existed, passes VALIDATE as long as the path exists afterward.

- **Example:** `output/Table1.tex` exists after the run → `present`. A script that was supposed to write `output/fig2.pdf` but crashed silently before that line → `missing`, listed explicitly.

#### CLEAN — `clean.py`

"Reachable" is a conservative BFS, not a strict one — it would rather under-flag than delete something live. The seed set is every script that directly produces an exhibit plus every script in `graph.script_order`; two expansion passes then add any script whose filename *stem* appears as a literal substring in any other script's text (catches both "this sub-script is sourced/called by a reachable one" and "this orchestrator calls a reachable script by name"). Separately, every `DataFile.path` in the graph is reachable regardless. Everything else on disk — except prose/config extensions (`.tex`, `.md`, `.yml`, …) and a fixed always-keep filename list — is a candidate orphan.

**Known limitation, not a bug**: an output file that *is* the exhibit itself (a figure PDF, a PNG) is never added to the reachable set — only scripts and data files are — so a figure the paper actually includes can show up as an "orphan." Documented in `demo/README.md`'s landuse_fanout and rcpp_rng sections; not something this check is meant to fix.

- **Blocking:** no — first encounter writes `CLEANUP.md` and continues with default action "keep"; a second run parses and applies author choices (delete / archive / keep-with-reason).
- **Example:** `old_cleaning_v3.R`, called by nothing, producing no exhibit → orphan, kind `script`. `output/fig1.pdf`, the actual figure the paper includes → also flagged orphan, kind `output` — the known limitation above, not a sign anything is wrong.

#### RNG-CHECK — `rng_check.py`

Per-language seed-regex / stochastic-call-regex pairs across 8 languages (R, Python, Stata, Julia, MATLAB, Fortran, C, C++ — 11 file extensions). Walks `graph.script_order` (falling back to sorted-path order for anything not graph-connected), tracking one boolean: once any script up to and including the current one has a real seed call, every stochastic call in every later script is considered covered — this is what lets one `set.seed()` in a master script cover everything it sources. A C++ RNG engine seeded from `std::random_device` does **not** count as seeded (entropy seeding is deliberately non-reproducible, so it's treated the same as no seed at all). The C++ patterns also cover Rcpp's embedding of R's own RNG (`Rcpp::rnorm`, `R::rnorm`, `norm_rand()`, `unif_rand()`, …), added specifically so an Rcpp routine drawing from R's RNG stream is caught the same way a plain R `rnorm()` call would be.

- **Blocking:** no.
- **Example:** `01_seed.R` has `set.seed(42)`; `02_analysis.R` has `rnorm(10)` with no seed of its own → not flagged, the upstream seed covers it. Swap which script runs first and the same `rnorm(10)` call is flagged.

#### MIXED-LANGUAGE-CHECK — `mixed_language_check.py`

Three independent sub-checks, one per embedding pattern. **Rcpp**: `library(Rcpp)` / `sourceCpp(...)` / `// [[Rcpp::` anywhere, or `LinkingTo: Rcpp` in `DESCRIPTION` → flagged if no `src/Makevars`/`Makevars.win`/`Makevars.in` exists anywhere in the project. **Cython**: `.pyx`/`.pxd` files or `pyximport`/`cythonize(...)` usage → flagged if no `setup.py` calling `cythonize()` and no `pyproject.toml` Cython build-system section. **MEX**: a C/C++ file defining `mexFunction` → flagged if no `.m`/`.sh` script calls `mex(...)`.

This check is deliberately **non-blocking**, unlike COMPILE-CHECK below — the embedding language's own tool (`sourceCpp()`, Cython's build backend, `mex()`) usually *can* auto-compile with default flags, so the package genuinely runs; the risk is a silently different compiled binary if the author's own machine relied on a flag (an OpenMP flag, an include path, a C++ standard) that was never recorded anywhere in the package.

- **Example:** `src/shocks.cpp` has `// [[Rcpp::export]]` and `#include <Rcpp.h>`, and no `src/Makevars` exists anywhere → one finding, non-blocking. The file's own comment can record what the author's personal (unshipped) `~/.R/Makevars` actually set — see `demo/rcpp_rng/src/shocks.cpp`.

#### SORT-CHECK — `sort_check.py`

Finds every `.do` file; skips the whole file if `set sortseed` appears anywhere in it (an explicit sign the author already thought about this). Otherwise, collects every `sort`/`gsort <varlist>` line lacking a `, stable` option, then scans the rest of the file for a `by`/`bysort ... : ... _n==1` or `_n==_N` pattern — "keep the first/last observation per group" — on the same line. If found, pairs it with the nearest *preceding* unstable sort as one finding.

This exists because Stata's default `sort` breaks ties among equal key values with an internal random tiebreaker that is **not** guaranteed stable across runs, Stata editions (SE vs. MP), or machine thread counts — unlike R's/Python's/Julia's sort, which is specified to preserve input order for ties. See Stata's own [`sortseed` docs](https://www.stata.com/help13.cgi?sortseed=) and the [`sort` manual](https://www.stata.com/manuals/dsort.pdf).

- **Blocking:** no.
- **Example:** `sort region` (3 respondents share each region code) then `by region: keep if _n==1`, no `, stable`, no `set sortseed` anywhere in the file → one finding, citing both line numbers. Add `, stable` to the sort, or `set sortseed` anywhere in the file, and it's not flagged.

#### FIDELITY — `fidelity_check.py` (wiring) + `check_exhibit_fidelity()` in `runner.py` (comparison)

Only runs at all if the author gave at least one directory in `reference_exhibit_dirs` at intake ([§3](SPECS.md#3-minimum-requirements-what-the-author-must-provide)) — the output files (figures/tables) as they stood when the paper was accepted. There is no other source: the compiled paper PDF is NOT usable as a reference by this mechanism (it would need page extraction and a visual/text diff, not a byte compare); if the author has nothing preserved separately from their working project, this step reports `attempted=False` and does nothing further — there is no reference to reconstruct one from.

Relative paths are resolved against **your original project folder**, not the temporary working copy, so `output/` means the `output/` you wrote. A directory that turns out to hold the *regenerated* exhibit itself (e.g. the working copy's own `output/`) is ignored and reported as such — comparing a file with itself would otherwise show a reassuring but meaningless "0 mismatches".

When directories are given: `fidelity_check.py` rebuilds the dependency graph fresh (not reusing an earlier one — the mtime evidence below needs current mtimes), then for every exhibit with a real producing script, searches every given directory (in author-given order) for a file matching the exhibit's **basename** — not full path, since the reference directory's layout has no reason to mirror the working copy's. If the same basename turns up in more than one given directory, that's recorded as a collision (the first directory's hit is still used for the comparison, but the collision is surfaced, not silently resolved) rather than risk a wrong match reporting false confidence.

For each match, `check_exhibit_fidelity()` compares **SHA-256** hashes — `hashlib.sha256(bytes).hexdigest()`, not MD5. On a hash mismatch, it walks the dependency graph backward from the exhibit's producing script through every upstream `DataFile` via the `produced_by` chain and reports a suspect for each one:

- If the project is a **git repo** and the file is tracked: `git log -1 --follow --format=%H %ad %an` (a real subprocess call) → exact commit, date, author, reported with `confidence="high"`.
- Otherwise: filesystem **mtime** → `confidence="low"`, with an explicit caveat that mtime is a lead, not proof (Dropbox sync, zip/unzip, and `scp` all rewrite mtimes without a real edit happening).

Separately, it checks the *producing script itself* (not the upstream data) for a wall-clock/PID/tempdir call (`Sys.time()`, `time.time()`, `getpid()`, …) via `nondeterminism.py` — if found, the mismatch is annotated "may be expected, not drift" rather than attributed to any file. Note this only covers that specific nondeterminism signature; an unseeded RNG draw (a different failure mode — see RNG-CHECK) produces a hash mismatch with no upstream-file suspect and no nondeterminism note at all, which is a real, demonstrated limitation — see `demo/rcpp_rng/`.

- **Blocking:** no, ever. **Written-ness is different from the siblings above**: `FIDELITY-REPORT.md` is written whenever the step actually runs (`attempted=True`), clean pass or not — unlike RNG-CHECK/MIXED-LANGUAGE-CHECK/SORT-CHECK, which only write on a finding. The author supplied a reference specifically to get an answer; a clean pass is itself worth confirming in writing. When `attempted=False`, nothing is written, but `DELIVERY_REPORT.md`'s Pipeline Summary table always carries a "not run — no reference exhibit directories were supplied" row either way, so the not-attempted state is visible in the final package too, not only recoverable by inspecting `PipelineResult` in code.
- **Known limitation, not fixed**: if a reference directory lives *inside* the working copy (plausible — e.g. a version-controlled `replication/reference/` folder), CLEAN runs before this step and has no knowledge of it — it lands every file there in `CLEANUP.md` as an orphan, even while `FIDELITY-REPORT.md` right next to it says everything matches. Same class of gap already documented for the demo fixtures' own `reference/` directories (see `demo/README.md`'s landuse_fanout section).
- **Example:** author gives `/Users/jane/old_submission/figs`; `output/fig1.pdf` matches a file there byte-for-byte → no finding. `output/Table1.tex` has no file named `Table1.tex` anywhere in the given directories → listed under "exhibits with no matching reference file," not silently skipped.

#### COMPILE-CHECK — `compile_check.py`

Finds every `.f90`/`.f95`/`.f`/`.for`/`.c`/`.cpp`/`.cc`/`.cxx` file, **excluding** any `.cpp`/`.cc`/`.cxx` that contains `// [[Rcpp::` or `#include <Rcpp.h>` (Rcpp-embedded sources are exempt — R's `sourceCpp()` *is* the build step for those, so this check would otherwise false-block every Rcpp package). For whatever compiled source remains, it looks for a build artifact: a named file (`Makefile`, `CMakeLists.txt`, `configure`, `build.sh`, `compile.sh`) at the project root or in `code/`, or any `.sh`/`.bat` script whose content invokes a compiler (`gcc`/`g++`/`gfortran`/`clang`/`cmake`/`make`).

This is the one check in this whole list that **blocks** — a standalone Fortran/C/C++ source genuinely cannot be run without knowing the exact compile command, and DeadReckoning has no way to guess it from disk (shell history isn't on disk).

- **Blocking:** yes — feeds the `compiled_language_no_build_script` gap into ASK.
- **Example:** `code/simulate.f90`, no Makefile/build.sh anywhere → blocks, asks for the exact compile command. An Rcpp-tagged `.cpp` sitting right next to it with no Makevars is exempt from this check (but still picked up, non-blocking, by MIXED-LANGUAGE-CHECK above).

#### GENERATE / BUILD / VALIDATE (docker) — `docker.py`

**GENERATE** writes a templated `Dockerfile`; for R, the base image is chosen by rule (geospatial packages present → `rocker/geospatial`, Stan packages → `rocker/stan`, 3+ tidyverse packages → `rocker/tidyverse`, else `rocker/r-ver`), tagged to the version/snapshot date CAPTURE found. System (apt) dependencies are mapped from the package list. `.dockerignore` excludes the secrets SCAN found plus all data directories. **BUILD**/**VALIDATE (docker)** are literal `subprocess.run(["docker", "build", ...])` / `["docker", "run", ...]` calls; failures are parsed for missing-package patterns and fed back into the Dockerfile — a Docker-specific echo of the native FIX loop.

**Mixed-language projects** get one image carrying every R/Python/Julia language CAPTURE found: the base is R's rocker image if R is present (else Python's, else Julia's), the other languages are layered on top (Julia from the official tarball, run through a wrapper so it loads its own bundled libraries; stdlibs and `*_jll` packages are never `Pkg.add`ed), and with no single master script the container runs every script in dependency order, each with its own interpreter (`Rscript code/clean.R && julia code/combine.jl`). Stata/MATLAB are proprietary and cannot be layered in; the Dockerfile notes that. The build/run fix loop is capped at 5 rounds, and restricted-data runs never call the LLM from it.

- **Example:** an R project using `sf` and `terra` gets `rocker/geospatial:<version>` instead of the generic `rocker/r-ver` image. `demo/coauthor_drift` (R + Julia) gets one `rocker/r-ver` image with Julia added.

#### DELIVER — `deliver.py`

Renders the final `AGENT_README.md` (AEA-style computational-requirements section — every language CAPTURE found, with its own packages and snapshot date — auto-filled from the exhibit→script table GRAPH built) and `DELIVERY_REPORT.md`, then zips the working copy with `zipfile`, excluding hidden/internal directories and DeadReckoning's own working files (`QUESTIONS.md`, `CLEANUP.md`, etc.). There is no runtime measurement anywhere in the pipeline — `runtime_estimate` is the author's own intake answer ("minutes"/"hours"/"days"), never a measured wall-clock value. `DELIVERY_REPORT.md`'s Pipeline Summary table includes a Fidelity row stating whether FIDELITY ran at all and, if so, how many exhibits matched.

#### DATA-EXHIBIT-MAP.md — `provenance.py`

Not a separate check — reuses the `produced_by` edges GRAPH already built. For each exhibit, walks backward through however many intermediate write/read hops stand between it and a raw (non-produced) input, rendering one traced chain per exhibit.

- **Example:** `Table1.tex` ← `simulate.R` ← `survey_prepped.dta` ← `prep_survey.do` ← `survey_raw.csv` (raw, no producer) → rendered as one line in the data availability statement.

#### DATA-PROFILE — `data_profile.py`

Only runs for restricted-data projects. For every non-external data file GRAPH found, reads **only** the header and counts rows of `.csv`/`.tsv` files (streamed, no cell value is ever read into the output) and writes `DATA-STRUCTURE-SUMMARY.md` into the working copy — local only, never transmitted. Other formats (`.dta`, `.xlsx`, `.rds`, `.parquet`, …) are listed with a note that their structure is not introspectable without an extra dependency.

- **Blocking:** no.
- **Example:** `data/panel.csv` → `8 rows, columns: region_id, revenue`; `data/survey.dta` → listed, structure not introspected.

Other commands, for a quicker look without running anything:
```bash
uv run deadreckoning check /path/to/your/project   # GRAPH + CAPTURE only — no execution
uv run deadreckoning graph /path/to/your/project   # dependency graph + gap report
uv run deadreckoning detect-stata                  # is Stata installed and on PATH?
```

**Want to see it work before pointing it at your own paper?** [`demo/`](demo/) has seven runnable, narrated walkthroughs — a rigged toy paper, two slices of real published packages, two cases where nothing crashes at all (one of them R + Julia, ending in a two-language Docker build), a 3-language Rcpp package with three static leads found before anything runs, and a restricted-data run where the LLM stays off. The first three show every pipeline step live, including the LLM catching and fixing a real broken path; the fourth shows a run that passes DETECT through VALIDATE cleanly and is still wrong, and how FIDELITY catches it; the fifth scales that up to one shared input feeding six real exhibits, only three of which are actually stale, and shows FIDELITY telling them apart; the sixth shows SORT-CHECK, MIXED-LANGUAGE-CHECK, and RNG-CHECK each catching a different gap statically, and FIDELITY correctly flagging drift but misattributing its cause when the real cause is nondeterminism rather than a changed file; the seventh shows restricted mode — DATA-PROFILE, no LLM calls, the pipeline still running. See [`demo/README.md`](demo/README.md).

---

## Design and specs

The reasoning behind each step, the confidentiality protocol, the problem areas that make this hard, output files, and open questions are in **[SPECS.md](SPECS.md)** — grounded in what is actually implemented today, with any gap between that and a reasonable future feature called out explicitly rather than described as current behavior. Read it if you want to understand why the tool works this way or check what guarantees it actually makes; skip it if you just want to run the tool.
