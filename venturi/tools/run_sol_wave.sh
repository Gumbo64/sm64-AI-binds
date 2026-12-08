#!/usr/bin/env bash
# Full-auto Venturi sandboxed Codex wave runner:
#   1. Launches all workers listed in <wave_spec.tsv> in parallel via codex_sandbox_worker.sh
#      with KEEP_RUN=1 so worker archive buckets are preserved until merge.
#   2. Waits for all workers cleanly.
#   3. Merges all worker `run/` archive buckets into runs/ds_swarm/shared_archive/<atlas_stem>/run
#      via tools/merge_wave_buckets.sh, then prunes per-worker `run/` dirs (disk guard).
#   4. Auto-runs Frame-0 `venturi_cli.py verify` on candidate `master*.m64` (120★ + Grand Star).
#   5. Summarizes worker outputs (RESULT_M64, SAVED_F, ATLAS_CHANGE, ALGO_PROPOSAL, FEEDBACK)
#      and git diff stats for any `--worktree` branches (`worker/<id>`) for coordinator review.
#   6. Logs wave results into runs/ds_swarm/wave_ledger.tsv.
#
# Usage:
#   tools/run_sol_wave.sh <wave_id> <timeout_secs> <wave_spec.tsv> [merge_atlas_json]
#
# wave_spec.tsv format (tab-separated, `#` comments and blank lines ignored):
#   worker_id	model	effort	mode(ro|worktree)	prompt_file

set -euo pipefail

WAVE_ID="${1:?usage: run_sol_wave.sh <wave_id> <timeout_secs> <wave_spec.tsv> [merge_atlas_json]}"
TIMEOUT_S="${2:?missing timeout_secs}"
SPEC_FILE="${3:?missing wave_spec.tsv}"
MERGE_ATLAS="${4:-engine/atlases/star120_jp.json}"

REPO="/workspaces/sm64-combined/sm64-AI-binds"
ROOT="$REPO/venturi"
cd "$ROOT"

[ -f "$SPEC_FILE" ] || { echo "ERROR: spec file not found: $SPEC_FILE" >&2; exit 2; }

ATLAS_STEM="$(basename "$MERGE_ATLAS" .json)"
SHARED_ARCHIVE="runs/ds_swarm/shared_archive/$ATLAS_STEM"
LEDGER="runs/ds_swarm/wave_ledger.tsv"
QUOTA_FILE="runs/ds_swarm/quota.env"
mkdir -p runs/ds_swarm "$SHARED_ARCHIVE"

# Optional user-updated subscription % file (FABLE_PCT, OPUS_PCT, SOL_PCT, OPENCODE_PCT)
FABLE_PCT=0; OPUS_PCT=0; SOL_PCT=0; OPENCODE_PCT=0
[ -f "$QUOTA_FILE" ] && source "$QUOTA_FILE"

# Auto-query live OpenCode Go usage (rolling/weekly/monthly) before spawning!
WAVE_META_DIR="runs/ds_swarm/$WAVE_ID"
mkdir -p "$WAVE_META_DIR"
OC_BEFORE_STR="(unavailable)"
if OC_JSON=$(python3 tools/opencode_go_usage.py 2>/dev/null); then
  printf '%s\n' "$OC_JSON" > "$WAVE_META_DIR/opencode_usage_before.json"
  OC_BEFORE_STR=$(python3 -c 'import json,sys; u=json.load(sys.stdin).get("usage",{}); r=u.get("rolling",{}).get("percent",0); w=u.get("weekly",{}).get("percent",0); m=u.get("monthly",{}).get("percent",0); print(f"rolling={r}% weekly={w}% monthly={m}% max={max(r,w,m)}%")' <<< "$OC_JSON" 2>/dev/null || echo "(parse-err)")
  OC_LIVE_MAX=$(python3 -c 'import json,sys; u=json.load(sys.stdin).get("usage",{}); print(int(max(u.get("rolling",{}).get("percent",0), u.get("weekly",{}).get("percent",0), u.get("monthly",{}).get("percent",0))))' <<< "$OC_JSON" 2>/dev/null || echo 0)
  if [ "${OC_LIVE_MAX:-0}" -gt "${OPENCODE_PCT:-0}" ]; then
    OPENCODE_PCT="$OC_LIVE_MAX"
  fi
fi
echo "opencode_go_before: $OC_BEFORE_STR (effective OPENCODE_PCT=${OPENCODE_PCT}%)"

resolve_model() {
  local m="$1"
  if [[ "$m" == fable* ]] && [ "${FABLE_PCT:-0}" -ge 98 ]; then m="opus"; fi
  if [[ "$m" == opus* || "$m" == claude* ]] && [ "${OPUS_PCT:-0}" -ge 98 ]; then m="gpt-6.2-sol"; fi
  if [[ "$m" == gpt-* ]] && [ "${SOL_PCT:-0}" -ge 98 ]; then m="opencode-go/glm-5.4"; fi
  if [[ "$m" == opencode-go/* && "$m" != *deepseek-v4.1-flash* ]] && [ "${OPENCODE_PCT:-0}" -ge 98 ]; then
    m="opencode-go/deepseek-v4.1-flash"
  fi
  printf '%s' "$m"
}

# Parse spec
IDS=()
MODELS=()
EFFORTS=()
MODES=()
PROMPTS=()
while IFS=$'\t' read -r wid model effort mode pfile || [ -n "${wid:-}" ]; do
  [[ -z "${wid:-}" || "$wid" =~ ^[[:space:]]*# ]] && continue
  [ -f "$pfile" ] || { echo "ERROR: prompt file missing for $wid: $pfile" >&2; exit 2; }
  IDS+=("$wid")
  MODELS+=("${model:-gpt-6.2-sol}")
  EFFORTS+=("${effort:-high}")
  MODES+=("${mode:-ro}")
  PROMPTS+=("$pfile")
done < "$SPEC_FILE"

N="${#IDS[@]}"
[ "$N" -gt 0 ] || { echo "ERROR: no workers in $SPEC_FILE" >&2; exit 2; }

# Preflight: ensure fresh binaries & GPU sidecar status
python3 tools/venturi_cli.py doctor --fix >/dev/null
echo "=== LAUNCHING WAVE $WAVE_ID ($N workers, timeout=${TIMEOUT_S}s) ==="
date -u +"start_utc=%Y-%m-%dT%H:%M:%SZ"
df -h /workspaces/sm64-combined | tail -n 1

PIDS=()
WDIRS=()
for i in "${!IDS[@]}"; do
  wid="${IDS[$i]}"
  mdl="$(resolve_model "${MODELS[$i]}")"
  MODELS[$i]="$mdl"
  WDIRS+=("runs/ds_swarm/$wid")
  extra=()
  [ "${MODES[$i]}" = "worktree" ] && extra+=(--worktree)
  if [[ "$mdl" == opencode* || "$mdl" == *deepseek* ]]; then
    echo "  [spawn:deepseek] $wid ($mdl, mode=${MODES[$i]}) <- ${PROMPTS[$i]}"
    KEEP_RUN=1 tools/ds_sandbox_worker.sh "$wid" "$TIMEOUT_S" "${PROMPTS[$i]}" "$mdl" "${extra[@]}" &
  elif [[ "$mdl" == claude* || "$mdl" == fable* || "$mdl" == opus* || "$mdl" == sonnet* || "$mdl" == haiku* ]]; then
    echo "  [spawn:claude] $wid ($mdl/${EFFORTS[$i]}, mode=${MODES[$i]}) <- ${PROMPTS[$i]}"
    KEEP_RUN=1 tools/claude_sandbox_worker.sh "$wid" "$TIMEOUT_S" "${PROMPTS[$i]}" "$mdl" "${EFFORTS[$i]}" "${extra[@]}" &
  else
    echo "  [spawn:codex] $wid ($mdl/${EFFORTS[$i]}, mode=${MODES[$i]}) <- ${PROMPTS[$i]}"
    KEEP_RUN=1 tools/codex_sandbox_worker.sh "$wid" "$TIMEOUT_S" "${PROMPTS[$i]}" "$mdl" "${EFFORTS[$i]}" "${extra[@]}" &
  fi
  PIDS+=($!)
done

set +e
RCS=()
for i in "${!PIDS[@]}"; do
  wait "${PIDS[$i]}"
  RCS+=($?)
done
set -e

echo ""
echo "=== WAVE $WAVE_ID WORKERS FINISHED ==="
SUMMARY_RC=""
for i in "${!IDS[@]}"; do
  SUMMARY_RC+="${IDS[$i]}=${RCS[$i]} "
done
echo "exit_codes: $SUMMARY_RC"

# Merge all worker `run/` archive buckets into shared persistent archive before pruning
echo ""
echo "=== MERGING ARCHIVE BUCKETS -> $SHARED_ARCHIVE ==="
tools/merge_wave_buckets.sh "$MERGE_ATLAS" "$SHARED_ARCHIVE" "${WDIRS[@]}" || \
  echo "WARNING: bucket merge returned non-zero; inspect worker run/ dirs manually."

# Per-worker summary + auto Frame-0 verify on candidate 120★ master m64s
echo ""
echo "=== WORKER REPORTS & CANDIDATE VERIFICATION ==="
BEST_MASTER_F=999999999
BEST_MASTER_PATH="-"
for i in "${!IDS[@]}"; do
  wid="${IDS[$i]}"
  wdir="runs/ds_swarm/$wid"
  echo "---------- $wid (rc=${RCS[$i]}) ----------"
  ls -lh "$wdir"/*.m64 "$wdir"/*/*.m64 "$wdir"/*.md "$wdir"/*.json 2>/dev/null | head -n 12 || true

  # Auto-verify any candidate master*.m64 (120★ + Grand Star)
  while IFS= read -r mfile; do
    [ -f "$mfile" ] || continue
    echo "  [verify 120★] $mfile"
    vout=$(python3 tools/venturi_cli.py verify "$mfile" --rom jp --expect-stars 120 --expect-grand-star 2>&1 || true)
    echo "$vout" | tail -n 6
    if echo "$vout" | grep -q "PASS"; then
      fhit=$(echo "$vout" | grep -oE 'grand_star[^0-9]*[0-9]+' | grep -oE '[0-9]+' | tail -n 1 || true)
      if [ -n "${fhit:-}" ] && [ "$fhit" -lt "$BEST_MASTER_F" ]; then
        BEST_MASTER_F="$fhit"
        BEST_MASTER_PATH="$mfile"
      fi
    fi
  done < <(find "$wdir" -maxdepth 2 -type f -name "master*.m64" 2>/dev/null | sort)

  # Print structured tags + tail of worker log
  grep -E '^(RESULT_M64|INCUMBENT_F|NEW_F|SAVED_F|VERIFY|ATLAS_CHANGE|ALGO_PROPOSAL|FEEDBACK)[:=]' "$wdir/worker.log" 2>/dev/null | tail -n 12 || true
  echo "  --- log tail ---"
  tail -n 15 "$wdir/worker.log" 2>/dev/null || true

  # Show worktree diff stat if applicable
  if [ "${MODES[$i]}" = "worktree" ]; then
    echo "  --- worktree branch worker/$wid vs obrrt-v2 ---"
    git -C "$REPO" log --oneline "obrrt-v2..worker/$wid" 2>&1 || true
    git -C "$REPO" diff --stat "obrrt-v2..worker/$wid" 2>&1 || true
  fi
done

# Record ledger line
if [ ! -f "$LEDGER" ]; then
  printf "utc_ts\twave_id\tworkers\tbest_master_f\tbest_master_path\texit_codes\n" > "$LEDGER"
fi
[ "$BEST_MASTER_F" = "999999999" ] && BEST_MASTER_F="-"
printf "%s\t%s\t%s\t%s\t%s\t%s\n" \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$WAVE_ID" "$N" "$BEST_MASTER_F" "$BEST_MASTER_PATH" "${SUMMARY_RC% }" >> "$LEDGER"

# Auto-query live OpenCode Go usage AFTER wave to measure per-model ROI/cost!
OC_AFTER_STR="(unavailable)"
if OC_AFTER_JSON=$(python3 tools/opencode_go_usage.py 2>/dev/null); then
  printf '%s\n' "$OC_AFTER_JSON" > "$WAVE_META_DIR/opencode_usage_after.json"
  OC_AFTER_STR=$(python3 -c 'import json,sys; u=json.load(sys.stdin).get("usage",{}); r=u.get("rolling",{}).get("percent",0); w=u.get("weekly",{}).get("percent",0); m=u.get("monthly",{}).get("percent",0); print(f"rolling={r}% weekly={w}% monthly={m}% max={max(r,w,m)}%")' <<< "$OC_AFTER_JSON" 2>/dev/null || echo "(parse-err)")
fi
echo "opencode_go_before: $OC_BEFORE_STR"
echo "opencode_go_after : $OC_AFTER_STR"

echo ""
echo "=== WAVE $WAVE_ID COMPLETE | best_verified_120=$BEST_MASTER_F ($BEST_MASTER_PATH) ==="
df -h /workspaces/sm64-combined | tail -n 1
