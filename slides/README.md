# DeadReckoning — 40-minute talk

Built from [`floswald/quarto-revealjs-clean`](https://github.com/floswald/quarto-revealjs-clean).
One source file, `dead-reckoning.qmd`, rendered twice via Quarto
profiles into two self-contained decks:

| Profile | Output | What all five narrated demos do |
|---|---|---|
| `cast` *(default)* | `_site/dead-reckoning.html` | Play pre-recorded asciinema casts, embedded inline — no terminal, no network, no API key needed in the room |
| `live` | `_site-live/dead-reckoning.html` | Cue slide tells you to alt-tab to a real terminal and run the real pipeline live |

All five demos (toy, bus, landuse, coauthor_drift, fanout) have both a
live cue and a recorded cast — there is no live-only demo left in the
deck. Demo 4 (coauthor drift / silent fidelity drift) needs no API key,
no Docker, no Stata license — fully unattended to record, and the
safest one to fall back to live if 1–3 misbehave. Demo 5 (fan-out +
chain fidelity) needs no API key, no Docker, but does need a local
Stata install (same as demo 3) *and* a local Julia install (CSV.jl,
DataFrames.jl) — the demo most likely to fail on an unfamiliar room's
setup, and so the one where the recorded fallback matters most.

## Rendering and deploying

Run everything from `slides/`.

**Online (cast profile)** — renders with the default profile and pushes to
the `gh-pages` branch. The repo is public, so watch the casts through for
anything private first.

```bash
quarto publish gh-pages
```

**Live (talk day)** — render into a separate folder, because both profiles
otherwise write to `_site/` and overwrite each other.

```bash
quarto render --profile live --output-dir _site-live
open _site-live/dead-reckoning.html
```

Keep the whole `_site-live/` folder together: the HTML needs `site_libs/`
and `img/` next to it.

**Cast recorded by hand** (`asciinema rec` without `record-casts.sh`):
generate the `.js` the deck loads, or the slide stays blank. For the toy demo:

```bash
uv run python3 make-cast-js.py offline-assets/casts/toy.cast CAST_TOY
```

## Recording the casts (one-time, before a cast-profile talk)

Needs a real terminal — `asciinema rec` needs a TTY. Every demo script
runs with `--pause`: it halts before each pipeline step and waits for
you to hit Enter. Narrate out loud as you record, same as presenting
live, and press Enter when you're ready to move on — the recording ends
up paced like the real talk, not a sped-through unattended run. Run
from your own shell, not a sandboxed tool shell:

```bash
! bash record-casts.sh toy             # needs $ANTHROPIC_API_KEY, --skip-docker
! bash record-casts.sh bus             # needs $ANTHROPIC_API_KEY
! bash record-casts.sh landuse         # needs $ANTHROPIC_API_KEY + local Stata
! bash record-casts.sh coauthor_drift  # no API key, no Stata; runs a Docker step (prebuild once)
! bash record-casts.sh fanout          # needs local Stata + Julia
# or all five back to back:
! bash record-casts.sh all
```

All five need you at the keyboard, hitting Enter between steps as you
narrate; `toy` additionally needs you to answer act 1's intake
questionnaire for real, on camera, exactly as you would presenting
live — that's what makes the recording honest.

This writes `offline-assets/casts/{toy,bus,landuse,coauthor_drift,fanout}.cast`
and wraps each into a `.js` data-URL (via `make-cast-js.py`) so the deck
plays them offline, with no server and no CORS/`file://` issues.
Re-render the `cast` profile afterward to pick them up.

## Picking a strategy for the room

- **HDMI confirmed, comfortable live-coding:** present the `live` deck.
  All five demos are genuinely live. If any one hangs (API latency, a
  flaky typo in the live-typed intake answers, Stata/Julia not actually
  installed on the room's machine), don't fight it on stage — open the
  `cast` deck in a second tab, jump to the matching section, and narrate
  over the recording instead. That's why both decks exist, now for every
  demo, not just three of them.
- **No HDMI, unreliable wifi, or presenting remotely:** use the `cast`
  deck. Everything plays inline, self-contained, no live dependencies.

## Checklist before a live run

- `$ANTHROPIC_API_KEY` set in the shell you'll present from (demos 1–3)
- Local Stata install (demo 3; demo 1 only if not using `--skip-docker`;
  demo 5, same as demo 3)
- `$STATA_LICENSE_PATH` + the `stata18_5-mp` base image, only if you
  want the Docker act in demo 1 (otherwise pass `--skip-docker`)
- R + Julia on PATH (demo 4 — usually already true)
- Local Julia install with CSV.jl/DataFrames.jl (demo 5, for
  `combine_theta_summary.jl`)

## Files

- `dead-reckoning.qmd` — the one source file for both profiles
- `_quarto.yml` — profile group `[cast, live]`, default `cast`
- `record-casts.sh` / `make-cast-js.py` — recording + embedding helpers
- `offline-assets/` — local asciinema player + recorded casts (no CDN)
- `img/` — `picture.png` (the "it doesn't run anymore" screenshot),
  `coauthor_drift_timeline.svg` (the silent-drift timeline)
