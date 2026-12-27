"""Rewrite upstream's pyproject.toml for an instagrapi-relaxed-types release.

Only the release commit (upstream tag + fork files) gets this change; the fork's
master keeps upstream's pyproject.toml so upstream merges stay conflict-free.

Usage:
    python scripts/relax_pyproject.py --version 3.2.26 [path/to/pyproject.toml]
"""

import argparse
import sys
from pathlib import Path

import tomlkit
from packaging.version import Version

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "pyproject.toml"
DIST_NAME = "instagrapi-relaxed-types"
FORK_URL = "https://github.com/hyeonseungkang/instagrapi-relaxed-types"
UPSTREAM_URL = "https://github.com/subzeroid/instagrapi"
DESCRIPTION = "Unofficial fork of instagrapi with relaxed pydantic response schemas"


class PyprojectError(Exception):
    pass


def relax(source: str, version: str) -> str:
    doc = tomlkit.parse(source)
    project = doc.get("project")
    if project is None:
        raise PyprojectError("no [project] table")
    if "version" in project.get("dynamic", []) or "version" not in project:
        raise PyprojectError("project.version is not static")
    upstream_version = Version(str(project["version"]))
    if Version(version).base_version != upstream_version.base_version or (
        Version(version).pre != upstream_version.pre
    ):
        raise PyprojectError(
            f"release version {version} does not match upstream version {upstream_version}"
        )

    project["name"] = DIST_NAME
    project["version"] = version
    project["description"] = DESCRIPTION
    maintainers = tomlkit.array()
    maintainers.append(tomlkit.inline_table())
    maintainers[0]["name"] = "hyeonseungkang"
    project["maintainers"] = maintainers
    urls = tomlkit.table()
    urls["Repository"] = FORK_URL
    urls["Issues"] = f"{FORK_URL}/issues"
    urls["Changelog"] = f"{FORK_URL}/releases"
    urls["Upstream"] = UPSTREAM_URL
    urls["Upstream documentation"] = "https://subzeroid.github.io/instagrapi/"
    project["urls"] = urls
    return tomlkit.dumps(doc)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--version", required=True)
    args = parser.parse_args(argv)
    try:
        relaxed = relax(args.path.read_text(encoding="utf-8"), args.version)
    except PyprojectError as e:
        print(f"relax_pyproject: {args.path}: {e}", file=sys.stderr)
        return 2
    args.path.write_text(relaxed, encoding="utf-8")
    print(f"relax_pyproject: {args.path} -> {DIST_NAME} {args.version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
