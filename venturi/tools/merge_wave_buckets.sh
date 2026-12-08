#!/usr/bin/env bash
# Merge all Venturi worker `run/` archive buckets from a completed wave into one
# persistent shared archive (`runs/ds_swarm/shared_archive/<atlas_stem>/run`)
# using native `atlas_search --load-run ... --iterations 1`, then prune the
# per-worker `run/` dirs so disk stays healthy (>18 GB free).
#
# Pass --transplant-run <manifest> before worker dirs to queue a lazy prefix
# update. The published archive owns its pending inputs after workers are pruned.
# Usage:
#   tools/merge_wave_buckets.sh <atlas.json> <shared_out_dir> [--transplant-run <manifest>] <worker_dir_1> ...
#
# Example:
#   tools/merge_wave_buckets.sh engine/atlases/star120_jp.json \
#     runs/ds_swarm/shared_archive/star120_jp \
#     runs/ds_swarm/wave5_*

set -euo pipefail
ATLAS="${1:?usage: merge_wave_buckets.sh <atlas.json> <shared_out_dir> <worker_dir_1> ...}"
SHARED_OUT="${2:?missing shared_out_dir}"
shift 2

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# The lock lives beside the archive and stays valid across archive replacement.
# Both synchronous waves and independent slots use the same lock.
mkdir -p "$(dirname "$SHARED_OUT")"
exec 9>"${SHARED_OUT}.lock"
flock -x 9

BACKUP="${SHARED_OUT}.previous"
restore_archive() {
  if [ ! -e "$SHARED_OUT" ] && [ -d "$BACKUP" ]; then
    mv -T "$BACKUP" "$SHARED_OUT"
  fi
}
restore_archive
trap restore_archive EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

LOAD_ARGS=()
PORT_ARGS=()
PORT_MANIFESTS=()
PORT_SOURCES=()
FOUND_RUNS=()
while [[ "${1:-}" == --transplant-run ]]; do
  PORT_MANIFESTS+=("${2:?missing transplant manifest}")
  PORT_ARGS+=(--transplant-run "$2")
  shift 2
done
if [ "${#PORT_MANIFESTS[@]}" -gt 0 ]; then
  sources=$(python3 - "${PORT_MANIFESTS[@]}" <<'PYTHON'
import json
from pathlib import Path
import sys

for name in sys.argv[1:]:
    manifest = Path(name)
    print((manifest.parent / json.loads(manifest.read_text())["run"]).resolve())
PYTHON
  )
  mapfile -t PORT_SOURCES <<<"$sources"
fi

is_port_source() {
  local path source
  path=$(realpath -m -- "$1")
  for source in "${PORT_SOURCES[@]}"; do
    [[ "$path" == "$source" ]] && return 0
  done
  return 1
}

# Keep existing pending ports across merges. A selected transplant source is
# opened lazily instead of being replayed as an ordinary --load-run input.
if [ -f "$SHARED_OUT/run/tree.bin" ] && ! is_port_source "$SHARED_OUT/run"; then
  CUR_MB=$(du -sm "$SHARED_OUT/run" 2>/dev/null | cut -f1 || echo 0)
  if [ "${CUR_MB:-0}" -lt 80 ] || { [ -s "$SHARED_OUT/run/ports.json" ] && [ "$(cat "$SHARED_OUT/run/ports.json")" != "[]" ]; }; then
    LOAD_ARGS+=(--load-run "$SHARED_OUT/run")
  else
    echo "[merge_wave_buckets] Existing shared archive is ${CUR_MB}MB (>=80MB); starting fresh compact merge to keep <30s."
  fi
fi

for wdir in "$@"; do
  [ -d "$wdir" ] || continue
  while IFS= read -r rdir; do
    # Only merge non-empty Venturi run dirs
    if [ -f "$rdir/tree.bin" ]; then
      if ! is_port_source "$rdir"; then
        LOAD_ARGS+=(--load-run "$rdir")
      fi
      FOUND_RUNS+=("$rdir")
    fi
  done < <(find "$wdir" -maxdepth 3 -type d -name wt -prune -o -type d -name run -print 2>/dev/null | sort)
done

if [ "${#FOUND_RUNS[@]}" -eq 0 ] && [ "${#PORT_ARGS[@]}" -eq 0 ]; then
  echo "[merge_wave_buckets] No worker run/ dirs found to merge."
  exit 0
fi

TMP_OUT="${SHARED_OUT}.merging"
rm -rf "$TMP_OUT"
MERGE_FLAGS=()
if [ "${VENTURI_MERGE_NO_REBUILD:-0}" = 1 ]; then
  MERGE_FLAGS+=(--no-rebuild)
fi
unset VENTURI_MERGE_NO_REBUILD

echo "[merge_wave_buckets] Merging ${#FOUND_RUNS[@]} worker archive(s) into $SHARED_OUT ..."
timeout 180 python3 tools/venturi_cli.py run "$ATLAS" 2 \
  --rom jp --threads 4 --out "$TMP_OUT" \
  --save-budget-mb 512 "${MERGE_FLAGS[@]}" "${LOAD_ARGS[@]}" "${PORT_ARGS[@]}" -- \
  --iterations 1 --max-save-mb 512 || true

if [ -f "$TMP_OUT/run/tree.bin" ] && [ -f "$TMP_OUT/run/ports.idx" ] \
  && grep -qE '^done: 1 iterations,' "$TMP_OUT/search.log"; then
  rm -rf "$BACKUP"
  if [ -d "$SHARED_OUT" ]; then
    mv -T "$SHARED_OUT" "$BACKUP"
  fi
  mv -T "$TMP_OUT" "$SHARED_OUT"
  rm -rf "$BACKUP"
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
