#!/bin/sh
# Create/remove isolated worktrees for parallel translation agents.
# Usage: tools/wave_worktree.sh new <branch> [base-rev]
#        tools/wave_worktree.sh clean
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
cmd=${1:-}
case "$cmd" in
  new)
    branch=${2:?branch name required}
    base=${3:-HEAD}
    wt="$ROOT/tmp/wt-$branch"
    git branch -D "$branch" >/dev/null 2>&1 || true
    git worktree add -b "$branch" "$wt" "$base"
    echo "$wt"
    ;;
  clean)
    git worktree list --porcelain | awk '/^worktree /{print $2}' | grep "$ROOT/tmp/wt-" | while read -r d; do
      git worktree remove --force "$d" 2>/dev/null || true
    done
    ;;
  *)
    echo "usage: $0 new <branch> [base-rev] | clean" >&2
    exit 2
    ;;
esac
