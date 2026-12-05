#!/usr/bin/env bash
# Merge all OSS2 worker `run/` archive buckets from a completed wave into one
# persistent shared archive (`runs/ds_swarm/shared_archive/<atlas_stem>/run`)
# using native `atlas_search --load-run ... --iterations 1`, then prune the
# per-worker `run/` dirs so disk stays healthy (>18 GB free).
#
# Usage:
#   tools/merge_wave_buckets.sh <atlas.json> <shared_out_dir> <worker_dir_1> [worker_dir_2 ...]
#
# Example:
#   tools/merge_wave_buckets.sh oss2/atlases/star120_jp.json \
#     runs/ds_swarm/shared_archive/star120_jp \
#     runs/ds_swarm/wave5_*

set -euo pipefail
ATLAS="${1:?usage: merge_wave_buckets.sh <atlas.json> <shared_out_dir> <worker_dir_1> ...}"
SHARED_OUT="${2:?missing shared_out_dir}"
shift 2

ROOT="/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
cd "$ROOT"

LOAD_ARGS=()
FOUND_RUNS=()

# Include existing shared archive first so merges accumulate across waves!
if [ -d "$SHARED_OUT/run" ] && [ -f "$SHARED_OUT/run/manifest.json" -o -n "$(ls -A "$SHARED_OUT/run" 2>/dev/null)" ]; then
  LOAD_ARGS+=(--load-run "$SHARED_OUT/run")
fi

for wdir in "$@"; do
  [ -d "$wdir" ] || continue
  while IFS= read -r rdir; do
    # Only merge non-empty OSS2 run dirs
    if [ -n "$(ls -A "$rdir" 2>/dev/null)" ]; then
      LOAD_ARGS+=(--load-run "$rdir")
      FOUND_RUNS+=("$rdir")
    fi
  done < <(find "$wdir" -maxdepth 3 -type d -name "run" -not -path "*/wt/*" 2>/dev/null | sort)
done

if [ "${#FOUND_RUNS[@]}" -eq 0 ]; then
  echo "[merge_wave_buckets] No worker run/ dirs found to merge."
  exit 0
fi

TMP_OUT="${SHARED_OUT}.merging"
rm -rf "$TMP_OUT"
mkdir -p "$(dirname "$SHARED_OUT")"

echo "[merge_wave_buckets] Merging ${#FOUND_RUNS[@]} worker archive(s) into $SHARED_OUT ..."
python3 tools/oss2_cli.py run "$ATLAS" 2 \
  --rom jp --threads 4 --out "$TMP_OUT" \
  --save-budget-mb 2048 "${LOAD_ARGS[@]}" -- \
  --iterations 1 --max-save-mb 2048

if [ -d "$TMP_OUT/run" ]; then
  rm -rf "$SHARED_OUT"
  mv "$TMP_OUT" "$SHARED_OUT"
  echo "[merge_wave_buckets] Merged OK -> $SHARED_OUT/run ($(du -sh "$SHARED_OUT/run" | cut -f1))"
  for rdir in "${FOUND_RUNS[@]}"; do
    rm -rf "$rdir"
  done
  echo "[merge_wave_buckets] Pruned ${#FOUND_RUNS[@]} per-worker run/ dirs."
else
  echo "[merge_wave_buckets] WARNING: merge produced no run/ dir; keeping worker run/ dirs." >&2
  exit 1
fi
df -h /workspaces/sm64-combined | tail -n 1
