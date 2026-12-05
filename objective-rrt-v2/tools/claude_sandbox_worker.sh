#!/usr/bin/env bash
# Run one kernel-sandboxed (bwrap) Claude Code worker with:
#   - Entire filesystem mounted READ-ONLY (--ro-bind / /)
#   - ONLY runs/ds_swarm/<worker_id> writable (or isolated git worktree with --worktree)
#   - Other secrets (~/.ssh, ~/.gemini, ~/.codex, ~/.config/rclone, ~/.local/share/opencode)
#     masked with empty --tmpfs
#   - Isolated writable HOME=/tmp/claude_home (copying only .credentials.json, settings.json,
#     .claude.json) so parallel Claude workers never race on ~/.claude.json or ~/.claude/
#   - Own process group + cleanup trap so zero orphan atlas_search processes survive exit
#   - Set KEEP_RUN=1 to preserve worker `run/` dirs for wave-end bucket merging
#
# Usage:
#   tools/claude_sandbox_worker.sh <worker_id> <timeout_secs> <prompt_file> [model] [effort] [--worktree]
#
# Models: fable, opus, sonnet, haiku, or full model alias accepted by `claude --model`
# Effort: low, medium, high, xhigh, max (default: high)

set -euo pipefail
WORKER_ID="${1:?usage: claude_sandbox_worker.sh <worker_id> <timeout_secs> <prompt_file> [model] [effort] [--worktree]}"
TIMEOUT_S="${2:?missing timeout_secs}"
PROMPT_FILE="${3:?missing prompt_file}"
MODEL="${4:-fable}"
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
  --tmpfs /home/vscode/.codex \
  --tmpfs /home/vscode/.config/rclone \
  --tmpfs /home/vscode/.local/share/opencode \
  "${BIND_ARGS[@]}" \
  --die-with-parent \
  bash -c '
    set -u
    TIMEOUT_S="$1"; MODEL="$2"; EFFORT="$3"; WORKDIR="$4"; PROMPT="$5"
    mkdir -p /tmp/claude_home/.claude
    [ -f "/home/vscode/.claude.json" ] && cp "/home/vscode/.claude.json" "/tmp/claude_home/.claude.json" 2>/dev/null || true
    for f in .credentials.json settings.json; do
      [ -f "/home/vscode/.claude/$f" ] && cp "/home/vscode/.claude/$f" "/tmp/claude_home/.claude/$f" 2>/dev/null || true
    done
    cd "$WORKDIR"
    HOME=/tmp/claude_home CLAUDE_CONFIG_DIR=/tmp/claude_home/.claude \
      PATH="/home/vscode/.local/bin:$PATH" \
      timeout "$TIMEOUT_S" /home/vscode/.local/bin/claude \
        -p \
        --dangerously-skip-permissions \
        --model "$MODEL" \
        --effort "$EFFORT" \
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

echo "CLAUDE_WORKER=$WORKER_ID MODEL=$MODEL EFFORT=$EFFORT RC=$RC LOG=$LOG"
exit "$RC"
