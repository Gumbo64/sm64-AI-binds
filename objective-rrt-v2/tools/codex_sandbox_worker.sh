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
  # Only the worktree's own .git/worktrees metadata dir + WDIR are writable; obrrt-v2 stays RO!
  WT_GITDIR=$(git -C "$WT" rev-parse --git-dir)
  BIND_ARGS=(--bind "$WDIR" "$WDIR" --bind "$WT_GITDIR" "$WT_GITDIR")
  WORKDIR="$WT/objective-rrt-v2"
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
    TIMEOUT_S="$1"; MODEL="$2"; EFFORT="$3"; WORKDIR="$4"; PROMPT="$5"
    mkdir -p /tmp/codex_home
    for f in auth.json config.toml models_cache.json; do
      [ -f "/home/vscode/.codex/$f" ] && cp "/home/vscode/.codex/$f" "/tmp/codex_home/$f" 2>/dev/null || true
    done
    cd "$WORKDIR"
    CODEX_HOME=/tmp/codex_home timeout "$TIMEOUT_S" codex exec \
      --dangerously-bypass-approvals-and-sandbox \
      --skip-git-repo-check \
      -m "$MODEL" \
      -c "model_reasoning_effort=\"$EFFORT\"" \
      "$PROMPT"
  ' _ "$TIMEOUT_S" "$MODEL" "$EFFORT" "$WORKDIR" "$PROMPT" > "$LOG" 2>&1 &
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

if [ "${KEEP_RUN:-0}" != "1" ]; then
  find "$WDIR" -maxdepth 3 -type d -name "run" -exec rm -rf {} + 2>/dev/null || true
fi

echo "CODEX_WORKER=$WORKER_ID MODEL=$MODEL RC=$RC LOG=$LOG"
exit "$RC"
