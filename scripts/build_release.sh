#!/usr/bin/env bash
# Build an instagrapi-relaxed-types release from an upstream release tag.
# Used by .github/workflows/release.yml; also runnable locally:
#   scripts/build_release.sh <upstream-commit> <version> [fork-ref]
#
# Creates, on a detached HEAD, one commit on top of the upstream release:
#   - the fork's own files, taken from <fork-ref> (default: HEAD)
#   - the TypesBaseModel patch (apply_relaxed_patch.py)
#   - upstream workflows removed, as on master
#   - pyproject.toml renamed to instagrapi-relaxed-types <version>
# then tags it <version>-relaxed (annotated) and builds dist/.
# Needs python with libcst, tomlkit, packaging and build.
set -euo pipefail

upstream_sha=$(git rev-parse --verify "${1:?usage: build_release.sh <upstream-commit> <version> [fork-ref]}^{commit}")
version=${2:?version required}
fork_sha=$(git rev-parse --verify "${3:-HEAD}^{commit}")
release_tag="$version-relaxed"
fork_paths=(
  instagrapi/relaxed.py
  tests_relaxed.py
  tests_release.py
  scripts
  design
  README.md
  README.ko.md
  .github/workflows/relaxed-tests.yml
  .github/workflows/sync-upstream.yml
  .github/workflows/release.yml
)
fork_workflows=(".github/workflows/relaxed-tests.yml" ".github/workflows/sync-upstream.yml" ".github/workflows/release.yml")

if git rev-parse -q --verify "refs/tags/$release_tag" >/dev/null; then
  echo "Tag $release_tag already exists" >&2
  exit 1
fi

git switch -q --detach "$upstream_sha"
for path in "${fork_paths[@]}"; do
  if git cat-file -e "$fork_sha:$path" 2>/dev/null; then
    git checkout "$fork_sha" -- "$path"
  fi
done

python scripts/apply_relaxed_patch.py
while IFS= read -r file; do
  if [[ " ${fork_workflows[*]} " != *" $file "* ]]; then
    git rm -q -f -- "$file"
  fi
done < <(git ls-files -- .github/workflows)
python scripts/relax_pyproject.py --version "$version"

git add -A
git commit -q -m "Release $release_tag" \
  -m "instagrapi $version (upstream ${upstream_sha:0:7}) with relaxed pydantic schemas." \
  -m "Fork files from ${fork_sha:0:7}."
git tag -a "$release_tag" -m "instagrapi-relaxed-types $version" \
  -m "Upstream instagrapi release: $(git describe --tags --exact-match "$upstream_sha" 2>/dev/null || echo "${upstream_sha:0:7}")"
echo "Tagged $release_tag at $(git rev-parse --short HEAD)"

rm -rf dist
python -m build
