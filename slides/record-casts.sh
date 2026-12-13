#!/usr/bin/env bash
# Record the seven asciinema casts used by the "cast" profile of the deck.
#
# Run this yourself, interactively, from a real terminal — NOT via a
# sandboxed tool shell (asciinema needs a real TTY). Every demo runs with
# --pause: the script halts before each pipeline step and waits for you
# to hit Enter, same as presenting live — narrate out loud as you go,
# press Enter when you're done with that step, and the recording ends up
# paced like the real talk instead of racing through.
#
#   cd slides
#   ! bash record-casts.sh toy        # one demo at a time
#   ! bash record-casts.sh bus
#   ! bash record-casts.sh landuse
#   ! bash record-casts.sh coauthor_drift
#   ! bash record-casts.sh fanout
#   ! bash record-casts.sh rcpp_rng
#   ! bash record-casts.sh restricted
#   ! bash record-casts.sh all        # all seven, back to back
#
# Requirements per demo:
#   toy             - needs $ANTHROPIC_API_KEY (LLM fix-loop act). Act 1's
#                     "claim R-only" questionnaire is answered live, on
#                     camera, same as presenting. Runs the full pipeline
#                     (incl. Docker) when $STATA_LICENSE_PATH is set and the
#                     stata18_5-mp base image is built; run_demo.py falls
#                     back to --skip-docker on its own otherwise.
#   bus             - needs $ANTHROPIC_API_KEY. Runs the full pipeline incl.
#                     Docker build/run — no license/image prerequisite here.
#   landuse         - needs $ANTHROPIC_API_KEY + a local Stata install
#                     (native RUN step actually drives Stata).
#   coauthor_drift  - no API key, no Stata license (R + Julia only). Ends
#                     with a Docker build/run of ONE image carrying both
#                     languages: run the demo once first so the layers are
#                     cached and the recording doesn't sit on a download.
#   fanout          - no API key, no Docker, but needs a local Stata
#                     install AND a local Julia install (CSV.jl,
#                     DataFrames.jl) for combine_theta_summary.jl — see
#                     demo/landuse_fanout/Project.toml (local env, does
#                     not touch the global Julia environment).
#   rcpp_rng        - no API key, no Docker, but needs a local R + Rcpp
#                     toolchain (compiler for the on-the-fly sourceCpp())
#                     and a local Stata install for prep_survey.do.
#   restricted      - no API key, no Docker, no Stata/MATLAB license.
#                     The demo's whole point is that even a poisoned
#                     client with an API key set is never touched.
#

set -euo pipefail
cd "$(dirname "$0")/../demo"

OUT="../slides/offline-assets/casts"
mkdir -p "$OUT"

# toy/bus/landuse dispatch to Claude when a gap needs it; without a key
# they fall back to a no-op "skipped" branch instead of failing, so warn
# here rather than letting that pass silently.
require_api_key() {
  if [ -z "${ANTHROPIC_API_KEY:-}" ]; then
    echo "!!! \$ANTHROPIC_API_KEY is not set — $1 will skip its LLM-FIX step instead of running the full pipeline." >&2
  fi
}

record_toy() {
  require_api_key "toy"
  echo ">>> Recording toy demo (act 1 is interactive — answer as the author, claim R-only; --pause between pipeline steps)"
  asciinema rec --overwrite --window-size 100x28 -c "uv run python3 run_demo.py --pause" "$OUT/toy.cast"
}

record_bus() {
  require_api_key "bus"
  echo ">>> Recording bus_locations demo (--pause between pipeline steps)"
  asciinema rec --overwrite --window-size 100x28 -c "uv run python3 run_demo_bus_locations.py --pause" "$OUT/bus.cast"
}

record_landuse() {
  require_api_key "landuse"
  echo ">>> Recording landuse demo (--pause between pipeline steps)"
  asciinema rec --overwrite --window-size 100x28 -c "uv run python3 run_demo_landuse.py --pause" "$OUT/landuse.cast"
}

record_coauthor_drift() {
  echo ">>> Recording coauthor_drift demo (--pause between pipeline steps)"
  asciinema rec --overwrite --window-size 100x28 -c "uv run python3 run_demo_coauthor_drift.py --pause" "$OUT/coauthor_drift.cast"
}

record_fanout() {
  echo ">>> Recording landuse_fanout demo (needs local Stata + Julia; --pause between pipeline steps)"
  asciinema rec --overwrite --window-size 100x28 -c "uv run python3 run_demo_landuse_fanout.py --pause" "$OUT/fanout.cast"
}

record_rcpp_rng() {
  echo ">>> Recording rcpp_rng demo (needs local R + Rcpp toolchain + Stata; --pause between pipeline steps)"
  asciinema rec --overwrite --window-size 100x28 -c "uv run python3 run_demo_rcpp_rng.py --pause" "$OUT/rcpp_rng.cast"
}

record_restricted() {
  echo ">>> Recording restricted demo (no API key, no Docker, no Stata/MATLAB; --pause between pipeline steps)"
  asciinema rec --overwrite --window-size 100x28 -c "uv run python3 run_demo_restricted.py --pause" "$OUT/restricted.cast"
}

case "${1:-}" in
  toy) record_toy ;;
  bus) record_bus ;;
  landuse) record_landuse ;;
  coauthor_drift) record_coauthor_drift ;;
  fanout) record_fanout ;;
  rcpp_rng) record_rcpp_rng ;;
  restricted) record_restricted ;;
  all) record_toy; record_bus; record_landuse; record_coauthor_drift; record_fanout; record_rcpp_rng; record_restricted ;;
  *) echo "usage: $0 {toy|bus|landuse|coauthor_drift|fanout|rcpp_rng|restricted|all}"; exit 1 ;;
esac

echo
echo ">>> Wrapping recordings into data-URL JS for offline embedding..."
cd ../slides
for name in toy bus landuse coauthor_drift fanout rcpp_rng restricted; do
  cast="offline-assets/casts/$name.cast"
  if [ -f "$cast" ]; then
    uv run python3 make-cast-js.py "$cast" "CAST_$(echo "$name" | tr '[:lower:]' '[:upper:]')"
  fi
done

echo ">>> Done. Re-render the deck to pick up the new recordings:"
echo "    quarto render dead-reckoning.qmd --profile cast"
