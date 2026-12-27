"""Decide which upstream instagrapi release to publish as ``<version>-relaxed``.

Version scheme:
* PyPI version: the upstream version (``3.2.26``), or ``3.2.26.postN`` for a
  fork-only re-release. PyPI accepts only PEP 440 versions, so a ``-relaxed``
  suffix or a local version (``+relaxed``) cannot be uploaded.
* git tag / GitHub Release: ``<PyPI version>-relaxed``.

Without ``--tag``, picks the oldest upstream release at or above ``--floor``
that has no ``<version>-relaxed`` tag in the fork yet.

Usage:
    python scripts/plan_release.py --floor 3.2.26 [--tag 3.2.26 --post 1]

Writes upstream_tag, version, release_tag, prerelease and skip to
$GITHUB_OUTPUT when set, otherwise prints them.
"""

import argparse
import os
import re
import subprocess
import sys

from packaging.version import InvalidVersion, Version

UPSTREAM_URL = "https://github.com/subzeroid/instagrapi.git"
RELEASE_SUFFIX = "-relaxed"
# Same tag shapes upstream's publish workflow releases.
UPSTREAM_TAG_RE = re.compile(r"^\d+\.\d+\.\d+((a|b|rc)\d+)?$")


def remote_tags(url):
    out = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", url],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {line.split("refs/tags/", 1)[1] for line in out.splitlines() if "refs/tags/" in line}


def release_version(upstream_tag, post=0):
    version = Version(upstream_tag)
    if post:
        version = Version(f"{version}.post{post}")
    return str(version)


def release_tag(version):
    return f"{version}{RELEASE_SUFFIX}"


def plan(upstream_tags, fork_tags, floor, tag=None, post=0):
    """Return the release to make, or None when there is nothing to do."""
    if tag is not None:
        if tag not in upstream_tags:
            raise ValueError(f"upstream has no tag {tag!r}")
        candidates = [tag]
    else:
        floor_version = Version(floor)
        candidates = []
        for t in upstream_tags:
            if not UPSTREAM_TAG_RE.match(t):
                continue
            try:
                if Version(t) >= floor_version:
                    candidates.append(t)
            except InvalidVersion:
                continue
        candidates.sort(key=Version)
    for t in candidates:
        version = release_version(t, post)
        if release_tag(version) not in fork_tags:
            return {
                "upstream_tag": t,
                "version": version,
                "release_tag": release_tag(version),
                "prerelease": str(Version(t).is_prerelease).lower(),
            }
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--floor", required=True, help="oldest upstream release to publish")
    parser.add_argument("--tag", help="publish this upstream tag instead of the next unreleased one")
    parser.add_argument("--post", type=int, default=0, help="post-release number for a fork-only re-release")
    parser.add_argument("--upstream-url", default=UPSTREAM_URL)
    parser.add_argument("--fork-url", required=True)
    args = parser.parse_args(argv)
    if args.post and not args.tag:
        parser.error("--post needs --tag")

    result = plan(
        remote_tags(args.upstream_url),
        remote_tags(args.fork_url),
        args.floor,
        tag=args.tag or None,
        post=args.post,
    )
    outputs = result or {}
    outputs["skip"] = "true" if result is None else "false"
    lines = [f"{k}={v}" for k, v in outputs.items()]
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    if result is None:
        print("Nothing to release", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
