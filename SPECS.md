# DeadReckoning — specs and design rationale

Why each step exists, the confidentiality protocol, the problem areas that make this hard, and what is still open. For installation, quick start, and the per-step **Tool reference**, see the [README](README.md). Everything here is grounded in what is implemented today; gaps between that and a reasonable future feature are called out explicitly (and collected in [§11](#11-open-questions)).

---

## 1. Problem statement

### Creating working replication packages is challenging

Most economics papers take years to write. Code accumulates across multiple machines, collaborators, and software updates. Data lives in Dropbox, on a university server, or on a co-author's laptop. Figures get dragged into submission folders by hand. Numbers get typed into the paper directly. Nobody runs everything from scratch on a regular basis, because there is always a more pressing deadline.

Then the paper is accepted. The journal asks for a replication package. The author sits down to verify that everything still runs — and discovers it does not. Scripts reference files that moved. Software versions changed. Some figures exist on disk but nobody is sure which script produced them. A table in the paper cannot be traced to any piece of code.

**This is the moment this tool is designed for.** Not the ideal scenario where an author has been maintaining a clean, reproducible project all along — that author doesn't need this tool. This is for the author who has a paper, has code, has results, and now needs to reconstruct the computational pipeline that produced them.

The first and primary job of this agent is to help the author get their project into a state where all outputs can be regenerated from a clean start. Docker is what that state is packaged into at the end — so that a replicator at a journal can verify the results without installing the author's exact software stack by hand. 

### Why this is hard to do by hand

The author knows the project better than anyone, but faces a specific problem: the work was done incrementally over years, and the decisions made along the way — which version of a package was installed, where the data file was saved, which script produced a given figure — were never written down because they seemed obvious at the time. Recovering that information requires cross-referencing file timestamps, code history, output files, and the paper itself simultaneously. This is tedious and error-prone for a person. It is tractable for a tool that can read all of these sources at once and ask focused questions about what it cannot determine automatically.

What is actually hard about this problem is reconstructing a working pipeline from a messy, undocumented project, then verifying it runs, then fixing what breaks — a back-and-forth process that requires reading the project, asking questions, and trying things repeatedly.

---

## 2. Prior art and differentiation

| Tool | What it does | Why it's not enough here |
|------|--------------|--------------------------|
| `repo2docker` (Binder) | Auto-detects config, builds image | Notebook-world assumptions; needs declared config; no econ proprietary stack; no fix loop |
| `containerit` (Nüst) | Introspects an R session → Dockerfile | R-only; needs a live, clean session; no multi-language |
| rocker + Posit Package Manager | Dated CRAN snapshots solve R repro | Only works *if* the researcher already used it; most don't |
| `dataeditors/stata` images | BYO-license Stata in Docker | A base image, not a tool that adapts to a messy project |

---

## 3. Minimum requirements: what the author must provide

`intake.py` runs a fixed, ordered question list (`deadreckoning.intake.questionnaire()`) before anything else happens. This is the actual list, in order — not a freeform conversation, a specific CLI prompt per item:

| # | Key | Prompt | Mandatory? |
|---|-----|--------|------------|
| 1 | `restricted_data` | Does this project use data that is confidential, restricted, or covered by a DUA/IRB/NDA? | Yes — asked first, see [§4](#4-confidentiality-and-restricted-data) |
| 2 | `paper_tex_path` | Where is your `paper.tex`? (Enter to auto-detect) | No |
| 3 | `code_root` | Where is your code? | No |
| 4 | `master_script` | What is the master/entry script? (Enter to auto-detect) | No |
| 5 | `data_roots` | Where is your data? One or more locations, comma-separated. | No |
| 6 | `reference_exhibit_dirs` | Where are your output files stored — the figures/tables in your conditionally accepted paper PDF, right now? One or more paths (absolute, or relative to your project folder), comma-separated. | No — this is FIDELITY's reference; see its entry in the [Tool reference](README.md#tool-reference) |
| 7 | `last_run_date` | When did you last run this project successfully? | No |
| 8 | `languages_claimed` | Which languages does this project use? (Enter to auto-detect) | No |
| 9 | `has_stata_license` / `has_matlab_license` | Is a license available on this machine? | No — only shown if that language was claimed in #8 |
| 10 | `runtime_estimate` | Roughly how long does a full run take? | No |
| 11 | `target_journal` | Target journal or submission standard? | No |

Everything the author leaves blank falls back to auto-detection where one exists (e.g. `master_script`, language). There is no separate question for "where is your existing documentation" — that item doesn't exist in the current question list, despite being a natural thing to ask; see [§11](#11-open-questions). `--skip-intake` bypasses this entirely and relies only on the filename-based restricted-data check in [§4](#4-confidentiality-and-restricted-data) — which, on a hit, re-asks you (or fails safe to "restricted" when there is no terminal).

---

## 4. Confidentiality and restricted data

### 4.0 Why this matters

The only steps in this pipeline that call a remote LLM are LLM-FIX and ASK's optional gap hints (see the [Tool reference](README.md#tool-reference)), and even those send a narrow, scoped payload — an open-gaps list, a filename listing, snippets of candidate scripts, the last 2000 characters of stderr, and a list of fixes already tried. They never send data file contents. But DeadReckoning does not try to be clever about guessing what counts as sensitive, and a narrow payload today is not a guarantee against a more capable tool tomorrow. If there's any real chance a project contains restricted or confidential data — governed by a data use agreement, an IRB protocol, GDPR, or an NDA — **every LLM call is switched off for the whole run**. Everything else in the pipeline is already 100% local, so it keeps running.

### 4.1 What actually happens: restricted mode

Two independent signals mark a run as restricted:

1. **The intake question.** `restricted_data` is the first, mandatory question in the intake questionnaire ([§3](#3-minimum-requirements-what-the-author-must-provide)): "Does this project use data that is confidential, restricted, or covered by a DUA/IRB protocol/NDA?" If the author answers yes, the run is restricted — the author's own answer is believed without double-checking.
2. **The filename heuristic** (`confidentiality.py`'s `check_restricted`, documented under DETECT in the [Tool reference](README.md#tool-reference)) — runs even if the author answered "no". Filenames containing `restricted`, `confidential`, `nda`, `hipaa`, `pii`, `microdata`, `census`, `irs`, `hmda`, `nlsy`, `psid`, `sipp`, `acs_pums`, or the contextual "admin..." pattern trigger it. A hit is a lead, not proof (public-use extracts are often named this way), so the author is **re-asked about that specific hit** (interactively, or via `--restricted-override {yes,no}`); the run stays restricted unless they confirm it is a false positive (`restricted_override_safe`). No terminal and no flag fails safe: restricted.

**What restricted mode does** (`run_pipeline()` carries `restricted.is_restricted` as the single source of truth):

- A working copy is made and GRAPH, CAPTURE, SCAN, RESOLVE, RUN, VALIDATE, the static checks, and Docker all run as usual — they never leave the machine.
- `LLMDispatcher` (LLM-FIX) and `GapHintDispatcher` (ASK hints) refuse before building any prompt or creating an API client — an unconditional refusal, not a filter. This also covers the LLM fix loop inside the Docker step.
- DATA-PROFILE writes `DATA-STRUCTURE-SUMMARY.md`: row counts and column names of CSV/TSV files, never a cell value, never transmitted (other formats are listed as not introspectable).
- `AGENT_REPORT.md` records that restricted mode was on and why.
- A run that fails for a reason the LLM would normally fix **stays failed**; the author is expected to fix it by hand (the structure summary exists precisely so they can, with no data leaving their machine).

**Not part of the pipeline run**: `deadreckoning check` and `deadreckoning graph` (the quick, no-execution commands) still stop at an unconfirmed filename hit instead of entering restricted mode.

**What does not exist**: no scrubbed or partial LLM access for restricted data (no log redaction, no figure-description-only transmission), and no automatic synthetic-data substitute. LLM access is all-or-nothing.

### 4.2 What this does and doesn't protect against

- **Code is read and copied freely** — including any hardcoded constants or inline results a script happens to contain. The filename heuristic and the intake question are the only gates; neither one inspects code or data content for sensitive values.
- **The author's "no" is taken at face value.** If a project genuinely contains restricted data under a name the filename heuristic doesn't recognize, nothing else catches it, and the LLM stays on.
- **The AI provider's own data handling policies** apply to whatever LLM-FIX / ASK hints do send (gaps list, filenames, script snippets, stderr excerpt) on a non-restricted run. The author should check their DUA/IRB terms before running this on anything sensitive, same as with any tool that reads project files.

---

## 5. Core design principle: recover, don't ask

> "No lockfile" ≠ "the information is gone."

Most of what the author cannot remember is still on their disk. The agent's job is to turn something practically impossible for a person into something mostly tractable for a tool, with a clear account of what couldn't be recovered.

**The primary output is a working replication package — not a Docker image.**

Docker is added on top at the end. The package must run on the author's own machine without Docker, and on any machine with the right software installed. If it can't do that, it is not a replication package — it is a black box. The agent works toward a natively runnable package first; Docker is the final step that freezes the software environment for a replicator who doesn't want to install everything manually. This also means: **data is never copied into the Docker image**. The image contains only the software environment (operating system, language runtimes, packages). The replication package folder — code and data together — is attached to the container at run time. The package is the definitive source; the image contains no data.

### 5.0 The typical entry point: "paper accepted — does it still run?"

The tool is designed for a specific, very common moment: the author just received acceptance and needs to verify the project still reproduces before submitting the replication package. At that point, data files may have moved or been renamed, software versions have drifted, and nobody is certain which script produced which output. "Just run everything" fails immediately — the real first job is diagnostic, not generative: GRAPH has to build a complete picture of what traces to what before any native run or containerization is worth attempting. GRAPH's actual mechanism (regex-based `.tex` parsing, three-tier script matching, gap detection) is documented in full under **GRAPH** in the [Tool reference](README.md#tool-reference) in the README — this section is the motivation for why that step exists and runs first, not a second description of how it works.

### 5.1 Safety: working copy first, always

`run_pipeline()` makes a full copy of the project (`shutil.copytree`) before any scan, diagnosis, or modification happens, and never touches the original. That's the actual guarantee: a plain recursive copy to a temp directory, nothing more sophisticated.

```
Your project:  /Users/you/Dropbox/JPE_paper/          ← never touched
Working copy:  /tmp/dr_xxxxxxxx/JPE_paper/            ← everything happens here
```

**What this does not currently do**, despite being reasonable things to want: there is no disk-space check before copying (a project with data too large for the destination will just fail partway through, not get detected in advance and offered a workaround); there is no "ask permission before copying large files" step — everything in the project directory is copied, no size-based confirmation; and there is no git repository initialized inside the working copy for undo purposes — mistakes during the fix loop are not currently recoverable via git, only by re-running from the untouched original. These are tracked as open ideas, not current behavior — see [§11](#11-open-questions).

Secrets (filenames matching `.env`, `token`, `credential`, `password`, `.pem`, `.key` — the same patterns SCAN uses) are detected after the copy is made, not excluded from it; they're reported and excluded from the later Docker build context, not from the working copy itself.

---

### 5.2 How software versions are reconstructed (best to worst)

1. **Read whatever lockfile already exists first.** `renv.lock`, `Manifest.toml`/`Project.toml` (including the Julia version it was resolved with), `environment.yml`, `requirements.txt`, `pyproject.toml` — a static parse, not a live session query. Every language present is captured, not only the first: a project with a Julia `Manifest.toml` plus R scripts gets a Julia spec (primary, lockfile) and an R spec (date-inferred), and the Docker image carries both. None of R/Python/Julia get a live `sessionInfo()`/`pip freeze`/`Pkg.status()` subprocess call today; if no lockfile exists, the cascade falls straight to steps 2–3 below for those languages.

   **Stata is the one exception with a real live-environment read**: no lockfile standard exists for it, so `capture_stata_env()` runs `stata --version` against whatever binary is on `PATH` to get the version (not `creturn list` inside a running session — no session is started), and finds add-ons by statically scanning `.do` files for `ssc install`/`net install` lines, not by querying installed ado-files live.

2. **Use timestamps to find a date.**
   Exact versions are often unknown, but a *date* is usually recoverable and maps to a known software snapshot (Posit Package Manager for R, Julia registry state, conda channel state). Sources, in priority order: `.Rhistory`'s last timestamp (R only), `git log` on the project's own repo, or — as a last resort — the latest mtime among the project's own source files. The author could not easily derive "use the 2021-03-15 CRAN snapshot" from any of this by hand; a date plus a package list gets there automatically.

3. **Read the code to find the package list.**
   Parse every `library()`/`require()`, `using`/`import`, `ssc install`/`net install`, MATLAB `addpath`. This reliably produces the set of packages needed. **Package set + date ≈ versions.**

---

## 6. Agent steps: why this order

Every step's exact mechanism is in the [Tool reference](README.md#tool-reference) in the README — this section is the sequencing rationale, not a second description of what each step does. The pipeline has two distinct phases separated by the native validation gate: **everything up to and including VALIDATE (native) is about getting the replication package to work; Docker does not appear until that is done.** A broken pipeline wrapped in a Docker image is still a broken pipeline.

**Phase 0 — ask** (INTAKE, DETECT): the questionnaire runs first, and DETECT decides whether the run is restricted (no LLM calls from here on) before any file is copied.

**Phase 1 — understand the project** (GRAPH, COMPILE-CHECK, DATA-EXHIBIT-MAP, DATA-PROFILE, CAPTURE, SCAN): read-only. GRAPH is the step everything else depends on — it has to produce a complete picture of what traces to what before ASK can know what's actually missing.

**Phase 2 — repair the pipeline** (ASK, RESOLVE, FIX, LLM-FIX): ASK only surfaces what GRAPH/CAPTURE genuinely couldn't resolve from disk. The loops are bounded differently (see **FIX (deterministic)** and **LLM-FIX** in the [Tool reference](README.md#tool-reference)): the deterministic FIX loop runs at most 10 iterations; the native LLM-FIX loop has **no iteration cap** — the author is the stopping condition, since every proposed fix needs an explicit `y` (`n` stops immediately; `--auto-approve-fixes`, or no terminal, approves automatically), and the dispatcher also stops proposing after 3 stalled/repeated proposals; the Docker build/run fix loop is capped at 5 rounds. For restricted-data runs the LLM step never runs at all. A run that still fails is reported as failed.

**Phase 3 — validate natively** (RUN, VALIDATE): VALIDATE checks that every exhibit exists on disk after the run — it does **not** delete stale outputs first; a leftover file from a previous run that the current run never touches will still read as "present."

**Phase 4 — clean and containerize** (CLEAN, RNG-CHECK, MIXED-LANGUAGE-CHECK, SORT-CHECK, FIDELITY, GENERATE, BUILD, VALIDATE container): the three non-blocking static checks run right after CLEAN, before Docker — see their entries in the [Tool reference](README.md#tool-reference) for what each one matches. FIDELITY runs last of the four, after them — content-hash comparison against an author-supplied reference, only if `reference_exhibit_dirs` was given at intake; see its own entry in the [Tool reference](README.md#tool-reference). GENERATE/BUILD write and build a `Dockerfile` (one image carrying every R/Python/Julia language CAPTURE found) and `.dockerignore`; there is no separate `run.sh` or `docker-compose.yml` file — the equivalent `docker run` invocation (volume mount, license bind-mount, platform flag) is built and executed in-process by `docker.py`, not materialized as a standalone script.

**Phase 5 — deliver** (DELIVER): writes the final `AGENT_README.md`, `DELIVERY_REPORT.md`, and a `.zip` of the working copy — see [§9](#9-output-files) for the exact file list. In `run_pipeline()` DELIVER currently sits after the Docker step, so a default run (Docker skipped) stops before it; see [§11](#11-open-questions).

---

## 7. Problem areas (the parts most likely to cause trouble)

### 7.1 Record the environment vs. reconstruct it from code

- **Record** (`pip freeze`-style): more likely to produce something that runs, but includes packages the project doesn't need and hides the true dependencies.
- **Reconstruct** (derive the minimal environment from what the code actually uses): cleaner, easier to audit, but riskier and requires more iteration.

**Decision:** prefer reconstruction, fall back to recording only when reconstruction fails — and tell the author when that happens.

### 7.2 Proprietary and licensed software

Stata and MATLAB cannot be included in a distributable image. The established approach: **the author supplies the license at run time** — either by logging in or by providing a license file when starting the container; the image itself ships without a license.

- **Stata**: `dataeditors/stata` image (AEA Data Editor approach); license attached at runtime.
- **MATLAB**: official `mathworks/matlab` image ([hub.docker.com/r/mathworks/matlab](https://hub.docker.com/r/mathworks/matlab)); started with the `-browser` flag, which opens a browser window where the author must log in with a MathWorks account. **The author must be at the computer for the first run** — this step cannot be automated. The license must be set up for cloud use (Individual and Campus-Wide licenses qualify automatically). See section 8 for version and toolbox detection details.

The agent must detect Stata/MATLAB use early and follow the appropriate path — not silently produce a Docker image that cannot run.

### 7.3 Data and confidentiality

Data is **never** copied into the Docker image. The generated Dockerfile has no `COPY` instructions for data files, and `.dockerignore` excludes data directories — this is enforced by what the Dockerfile-writing code actually generates, not a warning layered on top. There is no separate `run.sh` or `docker-compose.yml` file that shows the attachment — see [§6](#6-agent-steps-why-this-order), the volume mount is built and run in-process.

Before any `docker push`, `docker.py` prints an explicit warning naming the image tag about to be pushed.

**When data cannot be shared**, journal practice recognizes a few fallbacks (access instructions, running on the author's own machine, data-provider certification, a synthetic substitute matching the real data's structure). None of these are automated today beyond one placeholder: `deliver.py` inserts a `TODO: describe access/download instructions` line in the generated `AGENT_README.md` for any data file it can't resolve — the author has to fill in the actual instructions. Generating a synthetic dataset automatically does not exist anywhere in this codebase (`grep -r "synthetic" src/` returns nothing); it's a reasonable feature to want, tracked in [§11](#11-open-questions), not something this tool does.

### 7.4 Data organization and external data dependencies

Most economics research projects keep code in one place and data somewhere else — Dropbox, a university network share, an HPC scratch directory. SCAN (see the [Tool reference](README.md#tool-reference)) classifies every external path it finds by substring match — Dropbox/OneDrive/Google Drive/iCloud/network-share/HPC-scratch/URL — and RESOLVE rewrites it to a project-relative path, recorded as a before/after pair in `AGENT_REPORT.md`.

**What's real vs. what isn't, beyond the rewrite itself:**

- SCAN detects download URLs (`download.file`, `requests.get`, `urlretrieve`, …) and lists them in `AGENT_REPORT.md` under "External downloads detected." It does **not** add a download step to any script — the URL is recorded, not acted on.
- `resolve.py`'s path-adoption step rewrites to idiomatic helpers for four languages: R (`here::here()`), Python (`pathlib`), Julia (`@__DIR__`), MATLAB (`fullfile()`). There is no equivalent Stata adoption — Stata paths get the same literal quoted-string rewrite everything else gets, not a global-macro restructuring.
- `data-manifest.csv` is real — written by `resolve.py` into `data/data-manifest.csv`, listing every data file found, its kind, and whether it was resolved.
- A missing data file (HPC scratch purged, a path that resolves to nothing) is surfaced as a gap, not auto-flagged into a specific "unrecoverable" document — see **ASK** in the [Tool reference](README.md#tool-reference) for which gap kinds actually block.

---

### 7.5 The LaTeX source as the starting point for tracing outputs

GRAPH's exact matching mechanism (exact/basename/copy-rename tiers) is documented under **GRAPH** in the [Tool reference](README.md#tool-reference); this is just the motivation and the one additional piece of real behavior not covered there: inline-exhibit detection.

Before matching file references, `graph.py` scans the `.tex` source for content embedded directly in the manuscript rather than pointed to by an external file — the worst reproducibility failure, since the number or figure then has no script behind it at all. Two patterns are actually implemented, both non-blocking:

| Pattern | Implemented? |
|---------|--------------|
| `tabular`/`table` content with no `\input{}` | Yes — `_find_inline_tables` |
| Regression-coefficient-shaped numbers (`0.047***`, `(0.012)`) in body text, outside any `\input{}` | Yes — `_find_inline_statistics` |
| Hardcoded `tikzpicture` coordinates | **No** — not implemented, despite being a reasonable thing to flag |

For the three classification outcomes that matter when a file-referenced exhibit doesn't trace cleanly (exists with no writer, exists at the wrong path, doesn't exist at all), see GRAPH's tiers and the blocking gap kinds listed under **ASK** in the [Tool reference](README.md#tool-reference) — all three raise a gap today, not a conversational back-and-forth. There is no `.Rhistory`/shell-history recovery step for finding an untraced exhibit's real source; `.Rhistory` is read only once, elsewhere, for a timestamp (CAPTURE's version-reconstruction fallback, [§5.2](#52-how-software-versions-are-reconstructed-best-to-worst)).

**The goal this pushes projects toward**: a script writes `figures/fig3b.pdf`, `paper.tex` includes `figures/fig3b.pdf`, and those two paths are identical — no manual copy step in between. That's what makes VALIDATE meaningful (it can only check existence at a path, not reconstruct a manual step). This is a design goal reflected in how GRAPH's gaps get raised, not a separate enforcement mechanism.

---

### 7.6 Removing files that are not needed

A project built over a decade accumulates: abandoned robustness checks, superseded model specifications, old cleaning scripts for a dataset that was dropped, figures that didn't survive the referee process, half-finished extensions. This is normal. It is also a problem for a clean replication package.

The output dependency graph already does the hard work. Once it is complete, tracing what is actually used is a simple traversal: start from every exhibit in the paper, walk backward through scripts and data. Everything not reached by this walk is a candidate for removal. This is the straightforward definition of "not needed to reproduce the paper."

#### What "not needed" looks like in practice

| Type | Example | Status |
|------|---------|--------|
| Script that produces no exhibit and is called by no other script | `old_cleaning_v3.R`, `robustness_heterogeneity_DROPPED.do` | Not needed — candidate for removal |
| Data file loaded by no script that is needed | `lfs_2012_raw_backup2.dta` | Not needed — candidate |
| Output file (figure, table) not referenced in `.tex` | `fig_appendix_old.pdf`, `tab_iv_abandoned.tex` | Not needed — candidate |
| Script that produces an intermediate file used by a needed script | `prep_panel.R` → `panel_clean.dta` → `main_regression.R` | Needed via chain — keep |

Note: intermediate files and the scripts that produce them are needed even if they don't appear directly in the `.tex`. The full chain is included.

#### Show before removing

Nothing is deleted on first encounter. `clean.py` writes `CLEANUP.md`, grouped into Orphan Scripts / Orphan Data / Orphan Outputs sections, one entry per candidate with its size and a blank `> Action:` line defaulting to `keep`. The author edits those lines (`delete`, `archive`, or `keep`) and re-runs; a second pass parses the choices and applies them.

#### Three choices per candidate

1. **Delete** — removed from the working copy, recorded in `AGENT_REPORT.md`.
2. **Keep** — stays, recorded as an explicit choice rather than an accidental default.
3. **Archive** — moved to an `archive/` subfolder in the working copy — not deleted, not included in the Docker image or submission package.

#### Why this matters for the container

A replication package with unneeded files is harder to check, larger to distribute, and confusing to a replicator trying to understand what to run. More practically: unneeded scripts that get accidentally run (for example, by a `source *` pattern or a "run all .do files" loop) can overwrite outputs or crash the process. Removing files that are not needed before containerization makes the validation step simpler and produces a genuinely complete but minimal package.

---

### 7.7 Apple Silicon and platform compatibility

Many researchers use M-series Macs; Stata and MATLAB images only run on x86 (amd64). `docker.py` forces `--platform linux/amd64` for Stata/MATLAB specifically — not as a blanket default. For R/Python/Julia it passes no `--platform` flag at all and lets Docker use the host's native architecture, since those images generally do have working arm64 builds.

### 7.8 What the author sees: automation with a clear record

Pure automation gets adoption but leaves the researcher unable to explain or change the output when a reviewer asks. The goal is **automation with a clear record**: a human-readable Dockerfile and a computational-requirements README (see [§9](#9-output-files) for exactly what's generated — no separate run script today, see [§11](#11-open-questions)), plus `AGENT_REPORT.md`'s plain-language log of what changed and why. The output is itself a reproducibility deliverable, not a black box.

---

## 8. Language-specific notes

- **R** — `library()`/`require()`/`::` calls; `renv.lock` if present; map date to Posit Package Manager snapshot; rocker base images.
- **Julia** — prefer existing `Project.toml`/`Manifest.toml`; `using`/`import` scan as fallback; lock registry state.
- **Python** — `requirements.txt`/`environment.yml`/`pyproject.toml`; `import` scan; conda vs pip distinction matters.
- **Stata** — version from `creturn`/code; `ssc install`/`net install` lines; collect installed ado-files. Critical: the agent writes a `_config.do` that redirects Stata's `sysdir` to a `code/ado/` folder inside the package and installs all user-written ado-files there at build time. Without this, `ssc install` at replication time silently fetches whatever current version exists, breaking version locking. All scripts must call `_config.do` before any `ssc`/`net install` line.
- **MATLAB** — `addpath`, toolbox usage detection; license + amd64 path. Use the official [`mathworks/matlab`](https://hub.docker.com/r/mathworks/matlab) image (tags available R2020b–R2026a). Start with the `-browser` flag (requires R2022a+): `docker run -it --rm -p 8888:8888 --shm-size=512M mathworks/matlab:rXXXXx -browser`. **This opens a browser window where the author must log in with a MathWorks account linked to a valid MATLAB license.** The license must be set up for cloud use — Individual and Campus-Wide licenses qualify automatically; institutional site licenses may require administrator action. Alternative: attach a network license file via `MLM_LICENSE_FILE=port@server`. The agent must detect the MATLAB release used (from `version` calls or `matlabroot` paths in code) and select the matching image tag. Also detect which toolboxes are called (`Signal Processing Toolbox`, `Statistics and Machine Learning Toolbox`, etc.) and list them in the README — they must be covered by the author's license and are not included in the base image.
- **C++/Fortran** — compiler setup and version.
- **Mixed-language projects** — all open-source languages (R, Python, Julia) share one image: R's rocker base if R is present (else Python's, else Julia's) with the others layered on; Stata and MATLAB cannot be layered into an open image and are noted in the Dockerfile instead.

---

## 9. Output files

### Replication package
- The working copy itself, with RESOLVE's path rewrites already applied
- `AGENT_README.md` — AEA-style computational requirements section, including the master script and a table mapping every traced exhibit to the script that produces it (`deliver.py`'s "Output Scripts" table, built from the dependency graph). Always generated, even if the author's own `README.md` exists — the two never collide.
- `data/data-manifest.csv` — every data file RESOLVE found, its kind, and whether it resolved to a project-relative path (written by `resolve.py`, not `deliver.py`)
- `AGENT_REPORT.md` — append-only log of path rewrites, fix-loop actions, and Docker fix-loop actions, started by `resolve.py` and appended to by `fix_loop.py` and `docker.py`
- `DELIVERY_REPORT.md`, and a `.zip` of the working copy — both written by `deliver.py`

### Docker setup
- `Dockerfile` — software environment only (OS + runtime + packages); no `COPY` of data files
- `.dockerignore` — excludes data directories and the secrets SCAN found

**Not generated**: a `docker-compose.yml` or `run.sh`. The volume mount, license bind-mount, and `--platform` flag are built as a `docker run` argument list and executed in-process by `docker.py` — there's no standalone script a replicator can read to see the equivalent command. Making that command visible as a real file is a reasonable thing to want; see [§11](#11-open-questions).

---

## 10. Why this matters and how to measure success

**What this is:** "Pass the JPE / AEA reproducibility check *before* you submit." This is the same build-run-fix loop a journal data editor performs by hand, moved earlier to the author.

**The architecture in one sentence:** the agent produces a replication package that runs natively, then adds a Docker image that freezes the software environment — data always lives in the package, never in the image.

**How to know it worked:** the master script, run both natively and inside the container with the package folder attached, produces every exhibit the paper uses — checked by existence, not content (see **VALIDATE** in the [Tool reference](README.md#tool-reference); neither run deletes stale outputs first today). Native run passes + container run passes = done. Native run fails = the package is broken; Docker cannot fix it.

---

## 11. Open questions

Gaps identified while auditing this README against the actual implementation — real missing features, not yet built, listed here instead of described as current behavior elsewhere in this document:

- **FIDELITY is now wired** (`reference_exhibit_dirs` at intake → `fidelity_check.py` → `check_exhibit_fidelity()`, see Tool reference) using a preserved exhibit snapshot as the reference, matched by basename, with collisions surfaced rather than silently resolved. Two things deliberately not done as part of that: (1) using the accepted compiled PDF itself as a fallback reference — would need page extraction and a visual/text diff, a different and harder mechanism than the byte compare this is built on; (2) threading `reference_exhibit_dirs` into CLEAN's reachable-set, so a reference directory living inside the working copy doesn't get listed as orphaned in `CLEANUP.md` (see FIDELITY's "known limitation" in the [Tool reference](README.md#tool-reference)) — a natural follow-up, not done here.
- **Restricted data: LLM all-or-nothing.** A restricted run keeps going locally with the LLM off ([§4](#4-confidentiality-and-restricted-data)), but there is no graduated access (filtered logs, figure descriptions, an automatically generated synthetic substitute), and DATA-PROFILE only introspects CSV/TSV — `.dta`/`.xlsx`/`.rds`/`.parquet` need an extra dependency that is not added. Authors with restricted data therefore fix LLM-solvable errors by hand.
- **DELIVER only runs after Docker.** `run_pipeline()` returns before DELIVER when Docker is skipped (the CLI default), so `AGENT_README.md`/`DELIVERY_REPORT.md`/the zip are not produced by a default run; the demo scripts call `run_deliver_step()` directly. Decoupling DELIVER from the Docker step is a natural follow-up.
- **Native LLM-FIX loop is uncapped.** Only the author's `y`/`n`, the dispatcher's 3-stall limit, and a passing run end it; `max_iterations` exists as an optional safety valve but nothing sets it.
- **Docker for mixed languages is open-source only.** Stata/MATLAB cannot be combined with R/Python/Julia in one image; a project with `.do` files is Stata-primary and gets only the Stata image (or manual-steps guidance), so its R/Python/Julia scripts are not installed in the container.
- **No disk-space check before copying**, and no git-based undo inside the working copy — see [§5.1](#51-safety-working-copy-first-always). A copy that fails partway through a too-large project isn't currently detected in advance.
- **VALIDATE doesn't delete stale outputs first.** A leftover file from a previous run can read as "present" even if the current run never touched it.
- **No materialized `docker run` equivalent.** The volume mount / license bind-mount / platform flag are built and executed in-process by `docker.py`; there's no `run.sh`/`docker-compose.yml` a replicator can read without running `deadreckoning` itself.
- How aggressively to fix versions automatically vs. show the choices to the author?
- Caching strategy for repeated builds during the fix loop (build times with x86 emulation and Stata are slow).
- Where does the image go after it is built — out of scope for v1, but the question will come up.
