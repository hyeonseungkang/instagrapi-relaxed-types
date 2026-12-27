#!/usr/bin/env bash
# Merge an upstream instagrapi commit into the current branch and re-apply the
# instagrapi-relaxed-types patch. Used by .github/workflows/sync-upstream.yml;
# also runnable locally:  scripts/sync_upstream.sh <upstream-commit>
#
# Conflicts are resolved automatically only in files the fork manages:
#   instagrapi/types.py  take upstream, then re-apply the patch with libcst
#   README.md, README.ko.md  keep the fork's README
#   .github/workflows/*  upstream CI is disabled in the fork: every workflow
#                        except the fork's own is deleted after the merge
# Anything else is left for a human.
#
# Exit codes: 0 merged and committed (or already up to date)
#             3 conflicts in other files (merge aborted; listed in conflicts.txt)
#             4 the patch script could not patch types.py (merge aborted)
# On exit 3 and 4 the branch upstream-sync-review is set to the upstream commit
# plus one commit removing upstream workflows, for a manual-review PR that
# cannot run upstream CI.
set -euo pipefail

upstream_sha=$(git rev-parse --verify "${1:?usage: sync_upstream.sh <upstream-commit>}^{commit}")
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
take_upstream=("instagrapi/types.py")
keep_fork=("README.md" "README.ko.md")
fork_workflows=(".github/workflows/relaxed-tests.yml" ".github/workflows/sync-upstream.yml" ".github/workflows/release.yml")

if git merge-base --is-ancestor "$upstream_sha" HEAD; then
  echo "Already up to date with upstream $upstream_sha"
  exit 0
fi

git merge --no-edit --no-commit --no-ff "$upstream_sha" || true
if ! git rev-parse -q --verify MERGE_HEAD >/dev/null; then
  echo "git merge did not start; see output above" >&2
  exit 1
fi

: > conflicts.txt
is_upstream_workflow() {
  [[ "$1" == .github/workflows/* && " ${fork_workflows[*]} " != *" $1 "* ]]
}

while IFS= read -r file; do
  if is_upstream_workflow "$file"; then
    git rm -q -f -- "$file"
    echo "Removed upstream workflow $file (conflict)"
  elif [[ " ${take_upstream[*]} " == *" $file "* ]]; then
    git checkout --theirs -- "$file" && git add -- "$file"
    echo "Resolved $file with upstream's version"
  elif [[ " ${keep_fork[*]} " == *" $file "* ]]; then
    git checkout --ours -- "$file" && git add -- "$file"
    echo "Resolved $file with the fork's version"
  else
    echo "$file" >> conflicts.txt
  fi
done < <(git diff --name-only --diff-filter=U)

# upstream_sha with upstream workflows removed, built without touching the
# working tree.
make_review_branch() {
  local index tree commit file
  index=$(mktemp)
  GIT_INDEX_FILE=$index git read-tree "$upstream_sha"
  while IFS= read -r file; do
    if is_upstream_workflow "$file"; then
      GIT_INDEX_FILE=$index git rm -q --cached -- "$file"
    fi
  done < <(GIT_INDEX_FILE=$index git ls-files -- .github/workflows)
  tree=$(GIT_INDEX_FILE=$index git write-tree)
  rm -f "$index"
  if [[ "$tree" == "$(git rev-parse "$upstream_sha^{tree}")" ]]; then
    commit=$upstream_sha
  else
    commit=$(git commit-tree "$tree" -p "$upstream_sha" \
      -m "Remove upstream workflows for review of upstream ${upstream_sha:0:7}")
  fi
  git update-ref refs/heads/upstream-sync-review "$commit"
  echo "Review branch upstream-sync-review at ${commit:0:7}"
}

if [[ -s conflicts.txt ]]; then
  echo "Unresolved conflicts:" >&2
  cat conflicts.txt >&2
  git merge --abort
  make_review_branch
  exit 3
fi

if ! python "$here/apply_relaxed_patch.py"; then
  git merge --abort
  rm -f conflicts.txt
  make_review_branch
  exit 4
fi
git add instagrapi/types.py

while IFS= read -r file; do
  if is_upstream_workflow "$file"; then
    git rm -q -f -- "$file"
    echo "Removed upstream workflow $file"
  fi
done < <(git ls-files -- .github/workflows)

git commit --no-edit -m "Merge upstream instagrapi ${upstream_sha:0:7}"
rm -f conflicts.txt
