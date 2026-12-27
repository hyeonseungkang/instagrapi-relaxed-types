"""Re-apply the instagrapi-relaxed-types patch to upstream's instagrapi/types.py.

The fork's only change to upstream code is:

* ``class TypesBaseModel(BaseModel)`` -> ``class TypesBaseModel(RelaxedBaseModel)``
* ``from instagrapi.relaxed import RelaxedBaseModel``

Upstream reformats that area from time to time, which makes a plain git merge
conflict. The sync workflow therefore takes upstream's ``types.py`` and runs
this script, which uses libcst so it does not depend on formatting.

Usage:
    python scripts/apply_relaxed_patch.py [--check] [path/to/types.py]

Exit codes: 0 patched (or already patched); 1 ``--check`` found it unpatched;
2 the file no longer has the shape this script expects (needs a human).
"""

import argparse
import sys
from pathlib import Path

import libcst as cst
import libcst.matchers as m

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "instagrapi" / "types.py"
TARGET_CLASS = "TypesBaseModel"
UPSTREAM_BASE = "BaseModel"
RELAXED_BASE = "RelaxedBaseModel"
IMPORT_MODULE = "instagrapi.relaxed"
IMPORT_LINE = f"from {IMPORT_MODULE} import {RELAXED_BASE}\n"


class PatchError(Exception):
    pass


def _is_relaxed_import(stmt: cst.CSTNode) -> bool:
    return m.matches(
        stmt,
        m.SimpleStatementLine(
            body=[
                m.ImportFrom(
                    module=m.Attribute(
                        value=m.Name("instagrapi"), attr=m.Name("relaxed")
                    ),
                    names=[m.ZeroOrMore(), m.ImportAlias(name=m.Name(RELAXED_BASE)), m.ZeroOrMore()],
                )
            ]
        ),
    )


def _is_import(stmt: cst.CSTNode) -> bool:
    return m.matches(
        stmt, m.SimpleStatementLine(body=[m.OneOf(m.Import(), m.ImportFrom())])
    )


def patch_source(source: str) -> str:
    module = cst.parse_module(source)
    body = list(module.body)

    classes = [
        (i, s)
        for i, s in enumerate(body)
        if isinstance(s, cst.ClassDef) and s.name.value == TARGET_CLASS
    ]
    if len(classes) != 1:
        raise PatchError(f"expected one top-level class {TARGET_CLASS}, found {len(classes)}")
    idx, cls = classes[0]
    base_names = [a.value.value for a in cls.bases if isinstance(a.value, cst.Name)]
    if len(cls.bases) != 1 or len(base_names) != 1:
        raise PatchError(f"{TARGET_CLASS} should have exactly one plain base, got {len(cls.bases)}")
    if base_names[0] == UPSTREAM_BASE:
        body[idx] = cls.with_changes(
            bases=[cls.bases[0].with_changes(value=cst.Name(RELAXED_BASE))]
        )
    elif base_names[0] != RELAXED_BASE:
        raise PatchError(
            f"{TARGET_CLASS} inherits {base_names[0]}, expected {UPSTREAM_BASE} or {RELAXED_BASE}"
        )

    if not any(_is_relaxed_import(s) for s in body):
        import_indexes = [i for i, s in enumerate(body[:idx]) if _is_import(s)]
        if not import_indexes:
            raise PatchError(f"no import statements before {TARGET_CLASS}")
        insert_at = import_indexes[-1] + 1
        stmt = cst.parse_statement(IMPORT_LINE)
        stmt = stmt.with_changes(leading_lines=[cst.EmptyLine()])
        body.insert(insert_at, stmt)

    return module.with_changes(body=body).code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--check", action="store_true", help="only report whether the patch is applied")
    args = parser.parse_args(argv)

    source = args.path.read_text(encoding="utf-8")
    try:
        patched = patch_source(source)
    except PatchError as e:
        print(f"apply_relaxed_patch: cannot patch {args.path}: {e}", file=sys.stderr)
        return 2

    if patched == source:
        print(f"apply_relaxed_patch: {args.path} is already patched")
        return 0
    if args.check:
        print(f"apply_relaxed_patch: {args.path} is NOT patched", file=sys.stderr)
        return 1
    args.path.write_text(patched, encoding="utf-8")
    print(f"apply_relaxed_patch: patched {args.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
