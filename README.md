# instagrapi-relaxed-types

**English** | [한국어](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/README.ko.md)

A fork of [instagrapi](https://github.com/subzeroid/instagrapi) with relaxed [pydantic](https://docs.pydantic.dev/) schema validation.

- Upstream: https://github.com/subzeroid/instagrapi
- This is not an official instagrapi project.

## Installation

```bash
pip install instagrapi-relaxed-types
```

- Package on PyPI: [instagrapi-relaxed-types](https://pypi.org/project/instagrapi-relaxed-types/)
- The import name is `instagrapi`, the same as upstream.
  Replace `instagrapi` with `instagrapi-relaxed-types` in your dependencies.
- Do not install it together with `instagrapi`. Both ship the same `instagrapi` package files and overwrite each other.

## Versioning

There is one release per [upstream release](https://github.com/subzeroid/instagrapi/releases).

| | Format | Example |
|---|---|---|
| PyPI version | Same as upstream | `3.2.26` |
| git tag / [GitHub Release](https://github.com/hyeonseungkang/instagrapi-relaxed-types/releases) | `{release}-relaxed` | `3.2.26-relaxed` |
| Fork-only re-release | `.postN` | `3.2.26.post1` / `3.2.26.post1-relaxed` |

PyPI only accepts [PEP 440](https://peps.python.org/pep-0440/) versions, so the PyPI version cannot carry a `-relaxed` suffix.
`instagrapi-relaxed-types==3.2.26` is upstream `instagrapi==3.2.26` with the relaxation applied.
The reasoning is in [design/0002-release-versioning.md](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/design/0002-release-versioning.md).

## Background

instagrapi validates Instagram Private API responses against the pydantic models in [`instagrapi/types.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/instagrapi/types.py).
This validation is strict. When Instagram changes its API and a response loses a field or changes a value's format, instagrapi raises `ValidationError`.

A project that depends on instagrapi works fine as long as the response has the fields it uses.
Even so, the whole call fails on a schema error.
Upstream could fix this by following Instagram API changes quickly, but that is not always realistic.
This fork solves the problem without waiting for upstream.

## How it works

A runtime hook ([`instagrapi/relaxed.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/instagrapi/relaxed.py)) is attached to `TypesBaseModel`, which every response model inherits.
When a model class is created, it changes as follows:

- **Missing fields:** every required field becomes `Optional` with a default of `None`. A field missing from the response becomes `None` instead of an error.
- **Invalid values:** a value in the wrong format (for example `""` for an `HttpUrl` field) is replaced with the field's fallback and logged at WARNING on the `instagrapi.relaxed` logger.
  - The fallback is the upstream default if the field has one (`bio_links` becomes `[]`), otherwise `None`.
  - Values rejected by an upstream `@field_validator` follow the same rule.
  - The log records only the field name and error type, never the response value.
- **Identity fields stay strict:** `pk`, `id` and `username` are validated as strictly as upstream does, including inside nested models.
  Upstream code relies on validation errors on these fields to fall back to another endpoint, and to avoid building caches or requests from an unusable identifier.
- **Valid values:** validation and coercion work as before, and upstream defaults are kept.

The only change to upstream code is two lines in `instagrapi/types.py`: one import, and the parent class of `TypesBaseModel`.
Fields that upstream adds or changes are relaxed automatically.
The libcst codemod approach planned at first, and the reasons for choosing this one, are in [design/0001-schema-relaxation-approach.md](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/design/0001-schema-relaxation-approach.md).

```python
from instagrapi.types import User

User(pk="1", username="u")  # upstream: ValidationError (full_name etc. missing) / this fork: full_name=None, ...
User(pk="1")                # ValidationError in both: username is an identity field
```

## Upstream sync

[`.github/workflows/sync-upstream.yml`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/.github/workflows/sync-upstream.yml) checks upstream `master` every 6 hours (it can also be run manually).

1. [`scripts/sync_upstream.sh`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/scripts/sync_upstream.sh) merges upstream.
   - If `instagrapi/types.py` conflicts, it takes upstream's version and re-applies the two lines with [`scripts/apply_relaxed_patch.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/scripts/apply_relaxed_patch.py) ([libcst](https://github.com/Instagram/LibCST)).
   - If `README.md` conflicts, it keeps the fork's version.
   - Upstream CI is not used in this fork. Every file in `.github/workflows/` except the fork's own workflows (`relaxed-tests.yml`, `sync-upstream.yml`, `release.yml`) is deleted during the merge. This includes workflows that upstream adds later, such as `publish.yml`, which publishes to PyPI.
2. If [`tests_relaxed.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/tests_relaxed.py) passes, it pushes to `master`.
3. If another file conflicts, the patch cannot be applied, or the tests fail, it opens a PR from an `upstream-sync/<sha>` branch. Upstream workflows are removed from that branch too, and a branch that is already pending review is never overwritten.

Do not edit `instagrapi/types.py` by hand. It is overwritten with upstream's version on every sync.

Setup:
- **`SYNC_TOKEN` secret:** register it under Settings → Secrets and variables → Actions → **Secrets** tab → "New repository secret", with the name `SYNC_TOKEN` (not in the Variables tab).
  The value is a [fine-grained personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token) for this repository only, with read and write access to Contents, Pull requests and Workflows.
  It is needed because the merged upstream commits change `.github/workflows`, and pushes of workflow changes are rejected with the default `GITHUB_TOKEN`.
  The token is passed only to the push and PR steps, never to the steps that install and import upstream code.
  The token expires, so renew it in time.
- **Without `SYNC_TOKEN`:** enable "Allow GitHub Actions to create and approve pull requests" under Settings → Actions → General so the PR step works.
- **Schedules in a fork:** [scheduled workflows may be disabled by default in forks](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-workflow-runs/disabling-and-enabling-a-workflow). Check in the Actions tab that "Sync upstream" is enabled.

To run it locally:

```bash
git fetch https://github.com/subzeroid/instagrapi.git master
scripts/sync_upstream.sh FETCH_HEAD   # needs libcst
```

## Releases

[`.github/workflows/release.yml`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/.github/workflows/release.yml) checks upstream release tags every 6 hours (it can also be run manually).
It releases the oldest upstream release at or after 3.2.26 that has no `{release}-relaxed` tag yet ([`scripts/plan_release.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/scripts/plan_release.py)).

1. **Release commit** ([`scripts/build_release.sh`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/scripts/build_release.sh)): one commit on top of the upstream release tag, then tagged. It contains:
   - the fork's files
   - the `types.py` patch
   - upstream workflows removed
   - the name and version changed in `pyproject.toml` ([`scripts/relax_pyproject.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/scripts/relax_pyproject.py)). This change exists only in the release commit; `pyproject.toml` on `master` stays as upstream has it.
2. **Check:** installs the built wheel and runs the tests.
3. **PyPI upload:** uses [trusted publishing](https://docs.pypi.org/trusted-publishers/).
4. **Tag push and GitHub Release:** pushes the tag and creates a GitHub Release with the wheel and sdist attached.

To re-release a fork-only fix, enter `upstream_tag` (for example `3.2.26`) and `post` (for example `1`) under Actions → Release → Run workflow.
Releases run only from `master`; running the workflow from another branch does nothing.

If the build or the wheel test fails, `master` gets a `{version}-relaxed-failed` marker tag.
- Scheduled runs skip releases with that marker and move on to the next one, so one upstream tag that cannot be released does not block the later ones.
- After fixing the cause, set `upstream_tag` in Run workflow to release it again. The marker is removed on success.
- Failures that may be temporary, such as PyPI or GitHub errors, are not marked and are retried on the next scheduled run.

Setup:
- **PyPI pending publisher:** register it at https://pypi.org/manage/account/publishing/ with these values:
  - project: `instagrapi-relaxed-types`
  - owner: `hyeonseungkang`
  - repository: `instagrapi-relaxed-types`
  - workflow: `release.yml`
  - environment: `pypi`
- **`pypi` environment:** limit the deployment branches of `pypi` to `master` under Settings → Environments.
- **`SYNC_TOKEN`:** the same secret as the sync. The tag's history contains upstream workflow changes, so pushing it needs the Workflows permission.

## Tests

They run without an Instagram account.

```bash
pytest tests_relaxed.py tests_release.py
python scripts/apply_relaxed_patch.py --check   # is the types.py patch applied?
```

[`tests_relaxed.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/tests_relaxed.py) finds every pydantic model in the `instagrapi` package and checks it.
It fails if a model does not inherit `TypesBaseModel` and is therefore not relaxed.
[`tests_release.py`](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/tests_release.py) covers the release planner and the `pyproject.toml` rewrite.

## Limitations

- Direct key access in `instagrapi/extractors.py` (`data["id"]` and so on) is unchanged. If a key is missing from the response, a `KeyError` can be raised there.
- Invalid data that upstream rejected on purpose is now accepted and replaced with fallbacks (`None` or the upstream default). Invalid values are logged at WARNING on the `instagrapi.relaxed` logger.

## License

[MIT License](https://github.com/hyeonseungkang/instagrapi-relaxed-types/blob/master/LICENSE), the same as upstream.
