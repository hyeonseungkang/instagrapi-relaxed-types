"""Offline tests for the release scripts (scripts/plan_release.py, relax_pyproject.py)."""

import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


plan_release = _load("plan_release")
relax_pyproject = _load("relax_pyproject")

UPSTREAM = {"3.2.9", "3.2.25", "3.2.26", "3.2.27rc1", "3.2.27", "3.3.0", "v9", "nightly"}


def test_picks_oldest_unreleased_at_or_above_floor():
    result = plan_release.plan(UPSTREAM, {"3.2.26-relaxed"}, floor="3.2.26")
    assert result == {
        "upstream_tag": "3.2.27rc1",
        "version": "3.2.27rc1",
        "release_tag": "3.2.27rc1-relaxed",
        "failed_marker": "3.2.27rc1-relaxed-failed",
        "prerelease": "true",
    }


def test_failed_release_is_skipped_so_later_ones_are_not_blocked():
    fork = {"3.2.26-relaxed", "3.2.27rc1-relaxed-failed"}
    assert plan_release.plan(UPSTREAM, fork, floor="3.2.26")["upstream_tag"] == "3.2.27"
    fork |= {"3.2.27-relaxed-failed", "3.3.0-relaxed-failed"}
    assert plan_release.plan(UPSTREAM, fork, floor="3.2.26") is None


def test_explicit_tag_retries_a_failed_release():
    fork = {"3.2.26-relaxed-failed"}
    result = plan_release.plan(UPSTREAM, fork, floor="3.2.26", tag="3.2.26")
    assert result["release_tag"] == "3.2.26-relaxed"


def test_versions_compare_numerically_not_as_strings():
    result = plan_release.plan(UPSTREAM, set(), floor="3.2.10")
    assert result["upstream_tag"] == "3.2.25"


def test_nothing_to_release():
    released = {f"{t}-relaxed" for t in ("3.2.26", "3.2.27rc1", "3.2.27", "3.3.0")}
    assert plan_release.plan(UPSTREAM, released, floor="3.2.26") is None


def test_explicit_tag_and_post_release():
    result = plan_release.plan(UPSTREAM, {"3.2.26-relaxed"}, floor="3.2.26", tag="3.2.26", post=1)
    assert result["version"] == "3.2.26.post1"
    assert result["release_tag"] == "3.2.26.post1-relaxed"
    assert result["prerelease"] == "false"
    assert plan_release.plan(UPSTREAM, {"3.2.26-relaxed"}, floor="3.2.26", tag="3.2.26") is None


def test_explicit_tag_must_exist_upstream():
    with pytest.raises(ValueError):
        plan_release.plan(UPSTREAM, set(), floor="3.2.26", tag="9.9.9")


PYPROJECT = """\
[project]
name = "instagrapi"
version = "3.2.26"
description = "Fast and effective Instagram Private API wrapper"
dependencies = ["pydantic>=2.12.5,<2.15"]

[project.urls]
Homepage = "https://instagrapi.com"

[tool.setuptools.packages.find]
include = ["instagrapi*"]
"""


def test_relax_pyproject_renames_and_keeps_the_rest():
    import tomllib

    data = tomllib.loads(relax_pyproject.relax(PYPROJECT, "3.2.26.post1"))
    project = data["project"]
    assert project["name"] == "instagrapi-relaxed-types"
    assert project["version"] == "3.2.26.post1"
    assert project["dependencies"] == ["pydantic>=2.12.5,<2.15"]
    assert project["urls"]["Upstream"] == "https://github.com/subzeroid/instagrapi"
    assert "Homepage" not in project["urls"]
    assert data["tool"]["setuptools"]["packages"]["find"]["include"] == ["instagrapi*"]


@pytest.mark.parametrize("version", ["3.2.27", "3.2.26rc1"])
def test_relax_pyproject_rejects_mismatched_version(version):
    with pytest.raises(relax_pyproject.PyprojectError):
        relax_pyproject.relax(PYPROJECT, version)
