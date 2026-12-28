#!/bin/sh
# Clone the informative check-set repositories with history from 400 days
# before the earliest task, then fetch each base commit.
# Input: work/check_repos.csv (repo,created_at), data/tasks_check.csv.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT/work/repos" || exit 2
tail -n +2 "$ROOT/work/check_repos.csv" | while IFS=, read -r repo created; do
  dir=$(echo "$repo" | tr / _)
  since=$(date -j -v-400d -f "%Y-%m-%dT%H:%M:%SZ" "$created" +%Y-%m-%d)
  if [ ! -d "$dir" ]; then
    git clone -q --no-checkout --shallow-since="$since" "https://github.com/$repo.git" "$dir" || { echo "FAIL clone $repo"; continue; }
  fi
  grep ",$repo," "$ROOT/data/tasks_check.csv" | cut -d, -f4 | while read -r sha; do
    git -C "$dir" cat-file -e "$sha^{commit}" 2>/dev/null || git -C "$dir" fetch -q --shallow-since="$since" origin "$sha" || echo "FAIL fetch $repo $sha"
  done
  echo "done $repo $(du -sh "$dir" | cut -f1)"
done
