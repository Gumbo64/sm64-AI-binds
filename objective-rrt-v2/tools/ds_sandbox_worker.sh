#!/usr/bin/env bash
# Run one kernel-sandboxed (bwrap) OpenCode DeepSeek worker with:
#   - Entire filesystem mounted READ-ONLY (--ro-bind / /)
#   - ONLY runs/ds_swarm/<worker_id> writable (or isolated git worktree with --worktree)
#   - Secrets (~/.ssh, ~/.gemini, ~/.claude, ~/.codex, ~/.config/rclone) masked with empty --tmpfs
#   - Isolated OpenCode XDG state in /tmp so parallel workers never contend on SQLite
#   - Own process group + cleanup trap so zero orphan atlas_search processes survive exit
#   - Set KEEP_RUN=1 to preserve worker `run/` dirs for wave-end bucket merging
#
# Usage:
#   tools/ds_sandbox_worker.sh <worker_id> <timeout_secs> <prompt_file> [model] [--worktree]

set -euo pipefail
WORKER_ID="${1:?usage: ds_sandbox_worker.sh <worker_id> <timeout_secs> <prompt_file> [model] [--worktree]}"
TIMEOUT_S="${2:?missing timeout_secs}"
PROMPT_FILE="${3:?missing prompt_file}"
MODEL="${4:-opencode-go/deepseek-v4.1-flash}"
MODE="${5:-}"

REPO="/workspaces/sm64-combined/sm64-AI-binds"
ROOT="$REPO/objective-rrt-v2"
WDIR="$ROOT/runs/ds_swarm/$WORKER_ID"
mkdir -p "$WDIR"

PROMPT=$(cat "$PROMPT_FILE")
LOG="$WDIR/worker.log"
WORKDIR="$ROOT"
BIND_ARGS=(--bind "$WDIR" "$WDIR")

if [ "$MODE" = "--worktree" ]; then
  BRANCH="worker/$WORKER_ID"
  WT="$WDIR/wt"
  git -C "$REPO" worktree remove --force "$WT" 2>/dev/null || rm -rf "$WT"
  git -C "$REPO" branch -D "$BRANCH" 2>/dev/null || true
  git -C "$REPO" worktree add -b "$BRANCH" "$WT" HEAD >/dev/null
  WT_GITDIR=$(git -C "$WT" rev-parse --git-dir)
  BIND_ARGS=(--bind "$WDIR" "$WDIR" --bind "$WT_GITDIR" "$WT_GITDIR")
  WORKDIR="$WT/objective-rrt-v2"
fi

# Run inside its own session so we can reap any child atlas_search on exit/timeout.
setsid bwrap \
  --ro-bind / / \
  --dev /dev \
  --proc /proc \
  --tmpfs /tmp \
  --tmpfs /home/vscode/.ssh \
  --tmpfs /home/vscode/.gemini \
  --tmpfs /home/vscode/.claude \
  --tmpfs /home/vscode/.codex \
  --tmpfs /home/vscode/.config/rclone \
  "${BIND_ARGS[@]}" \
  --die-with-parent \
  bash -c '
    set -u
    TIMEOUT_S="$1"; MODEL="$2"; WORKDIR="$3"; PROMPT="$4"
    mkdir -p /tmp/oc_data/opencode /tmp/oc_state /tmp/oc_cache
    for f in auth.json opencode.db opencode.db-wal opencode.db-shm; do
      [ -f "/home/vscode/.local/share/opencode/$f" ] && cp "/home/vscode/.local/share/opencode/$f" "/tmp/oc_data/opencode/$f" 2>/dev/null || true
    done
    cd "$WORKDIR"
    XDG_DATA_HOME=/tmp/oc_data XDG_STATE_HOME=/tmp/oc_state XDG_CACHE_HOME=/tmp/oc_cache \
      timeout "$TIMEOUT_S" opencode run --standalone --auto -m "$MODEL" "$PROMPT"
  ' _ "$TIMEOUT_S" "$MODEL" "$WORKDIR" "$PROMPT" > "$LOG" 2>&1 &
WPID=$!

cleanup() {
  kill -TERM -- "-$WPID" 2>/dev/null || true
  sleep 1
  kill -KILL -- "-$WPID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

wait "$WPID"
RC=$?
trap - EXIT INT TERM
cleanup

# Preserve worker `run/` dirs when KEEP_RUN=1 so tools/merge_wave_buckets.sh can merge them first
if [ "${KEEP_RUN:-0}" != "1" ]; then
  find "$WDIR" -maxdepth 3 -type d -name "run" -exec rm -rf {} + 2>/dev/null || true
fi

echo "DS_WORKER=$WORKER_ID MODEL=$MODEL RC=$RC LOG=$LOG"
exit "$RC"
