# Shell helper sourced by the provider wrappers. The current worker directory
# stays writable in bwrap, while the main checkout and Git object store stay RO.
setup_worker_worktree() {
  local branch="worker/$WORKER_ID"
  local wt="$WDIR/wt"
  local gitdir worker_git key value
  if [ "${OSS2_SLOT_POOL_WORKTREE:-0}" = 1 ]; then
    worker_git="$WDIR/worker.git"
    git clone --quiet --bare --shared -- "$REPO" "$worker_git"
    for key in user.name user.email core.autocrlf; do
      if value=$(git -C "$REPO" config --get "$key"); then
        git -C "$worker_git" config "$key" "$value"
      fi
    done
    git -C "$worker_git" worktree add -b "$branch" "$wt" obrrt-v2 >/dev/null
  else
    git -C "$REPO" worktree remove --force "$wt" 2>/dev/null || rm -rf "$wt"
    git -C "$REPO" branch -D "$branch" 2>/dev/null || true
    git -C "$REPO" worktree add -b "$branch" "$wt" HEAD >/dev/null
    gitdir=$(git -C "$wt" rev-parse --git-dir)
    BIND_ARGS+=(--bind "$gitdir" "$gitdir")
  fi
  WORKDIR="$wt/objective-rrt-v2"
}
