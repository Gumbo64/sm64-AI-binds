#!/usr/bin/env bash
# Run one kernel-sandboxed (bwrap) Codex CLI worker:
#   - Entire filesystem mounted READ-ONLY (--ro-bind / /)
#   - ONLY runs/ds_swarm/<worker_id> writable (or pass --allow-repo-writes for trusted merge/compiler agents)
#   - Secrets (~/.ssh, ~/.gemini, ~/.claude, ~/.config/rclone, ~/.local/share/opencode) masked with --tmpfs
#   - Isolated CODEX_HOME in /tmp/codex_home (copying only auth.json + config.toml) so parallel Codex workers never lock SQLite
#   - Own process group + cleanup trap so zero orphan atlas_search processes survive exit
#
# Usage:
#   tools/codex_sandbox_worker.sh <worker_id> <timeout_secs> <prompt_file> [model] [effort] [--worktree]
#
# Modes:
#   default:    entire repo READ-ONLY; writable ONLY in runs/ds_swarm/<worker_id>/
#   --worktree: creates isolated git worktree on branch worker/<worker_id> under
#               runs/ds_swarm/<worker_id>/wt (shared target/ read-only) so worker can
#               propose Rust/Atlas/Directive diffs for Neon review without touching obrrt-v2/master!

set -euo pipefail
WORKER_ID="${1:?usage: codex_sandbox_worker.sh <worker_id> <timeout_secs> <prompt_file> [model] [effort] [--worktree]}"
TIMEOUT_S="${2:?missing timeout_secs}"
PROMPT_FILE="${3:?missing prompt_file}"
MODEL="${4:-gpt-6.2-sol}"
EFFORT="${5:-high}"
MODE="${6:-}"

REPO="/workspaces/sm64-combined/sm64-AI-binds"
ROOT="$REPO/venturi"
WDIR="$ROOT/runs/ds_swarm/$WORKER_ID"
mkdir -p "$WDIR"

PROMPT=$(cat "$PROMPT_FILE")
LOG="$WDIR/worker.log"
WORKDIR="$ROOT"
SHARED_NOTES="$ROOT/runs/ds_swarm/shared_notes"
mkdir -p "$SHARED_NOTES"
BIND_ARGS=(--bind "$WDIR" "$WDIR" --bind "$SHARED_NOTES" "$SHARED_NOTES")
SLOT_ARCHIVE="${VENTURI_SLOT_ARCHIVE_DIR:-}"
if [ -n "$SLOT_ARCHIVE" ]; then
  mkdir -p "$SLOT_ARCHIVE"
  BIND_ARGS+=(--bind "$SLOT_ARCHIVE" "$SLOT_ARCHIVE")
fi
SOFT_GRACE_S="${VENTURI_SOFT_GRACE_SECS:-300}"
HARD_TIMEOUT_S=$(( TIMEOUT_S + SOFT_GRACE_S ))
SOFT_EPOCH=$(( $(date +%s) + TIMEOUT_S ))
HARD_EPOCH=$(( SOFT_EPOCH + SOFT_GRACE_S ))
RUNTIME_HEADER="[RUNTIME HANDOFF & BUCKET CONTINUITY]
- Writable worker dir: $WDIR
- Writable shared notes dropbox (cross-slot dossiers/scans ONLY; never touch master_live): $SHARED_NOTES
- Soft check-in budget: ${TIMEOUT_S}s (epoch ${SOFT_EPOCH}; sentinel file $WDIR/.soft_checkin will be written then). Hard cutoff: +${SOFT_GRACE_S}s later (epoch ${HARD_EPOCH}). Before starting any new >5m search, check [ -f \"$WDIR/.soft_checkin\" ] or remaining time; once soft check-in fires, wrap up your current splice/verification, save best .m64 + HANDOFF.md + REPORT.md, and exit 0 cleanly!
- Persistent bucket continuity: ${SLOT_ARCHIVE:+Pass --load-run $SLOT_ARCHIVE/run (if tree.bin exists) and write/sync your best compact search run to $SLOT_ARCHIVE/run so buckets NEVER reset across check-ins! }Shared archive: $ROOT/runs/ds_swarm/shared_archive/star120_jp/run.${VENTURI_PREV_WORKER_DIR:+
- Previous check-in dir for this slot: $VENTURI_PREV_WORKER_DIR (read HANDOFF.md / REPORT.md first so you continue seamlessly without repeating work!).}
---
"
PROMPT="${RUNTIME_HEADER}${PROMPT}"

if [ "$MODE" = "--worktree" ]; then
  source "$(dirname -- "${BASH_SOURCE[0]}")/sandbox_worker_git.sh"
  setup_worker_worktree
fi

setsid bwrap \
  --ro-bind / / \
  --dev /dev \
  --proc /proc \
  --tmpfs /tmp \
  --tmpfs /home/vscode/.ssh \
  --tmpfs /home/vscode/.gemini \
  --tmpfs /home/vscode/.claude \
  --tmpfs /home/vscode/.config/rclone \
  --tmpfs /home/vscode/.local/share/opencode \
  "${BIND_ARGS[@]}" \
  --die-with-parent \
  bash -c '
    set -u
    HARD_TIMEOUT_S="$1"; MODEL="$2"; EFFORT="$3"; WORKDIR="$4"; PROMPT="$5"
    mkdir -p /tmp/codex_home
    for f in auth.json config.toml models_cache.json; do
      [ -f "/home/vscode/.codex/$f" ] && cp "/home/vscode/.codex/$f" "/tmp/codex_home/$f" 2>/dev/null || true
    done
    cd "$WORKDIR"
    CODEX_HOME=/tmp/codex_home timeout --foreground --kill-after=5s "$HARD_TIMEOUT_S" codex exec \
      --dangerously-bypass-approvals-and-sandbox \
      --skip-git-repo-check \
      -m "$MODEL" \
      -c "model_reasoning_effort=\"$EFFORT\"" \
      "$PROMPT"
  ' _ "$HARD_TIMEOUT_S" "$MODEL" "$EFFORT" "$WORKDIR" "$PROMPT" > "$LOG" 2>&1 &
WPID=$!
# Soft check-in watchdog: drops sentinel file at TIMEOUT_S while allowing +SOFT_GRACE_S for clean wrap-up.
(
  sleep "$TIMEOUT_S"
  date -u +"SOFT_CHECKIN_UTC=%Y-%m-%dT%H:%M:%SZ GRACE_S=${SOFT_GRACE_S}" > "$WDIR/.soft_checkin" 2>/dev/null || true
) &
WATCHDOG_PID=$!

cleanup() {
  kill "$WATCHDOG_PID" 2>/dev/null || true
  kill -TERM -- "-$WPID" 2>/dev/null || true
  sleep 1
  kill -KILL -- "-$WPID" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

RC=0
wait "$WPID" || RC=$?
trap - EXIT INT TERM
cleanup

if [ "${KEEP_RUN:-0}" != "1" ]; then
  find "$WDIR" -maxdepth 3 -type d -name "run" -exec rm -rf {} + 2>/dev/null || true
fi

echo "CODEX_WORKER=$WORKER_ID MODEL=$MODEL RC=$RC LOG=$LOG"
exit "$RC"
