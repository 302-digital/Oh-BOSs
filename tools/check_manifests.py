#!/usr/bin/env python3
"""Validate own manifests and guard against non-LGPL-3 licenses anywhere in the tree."""

import argparse
import ast
import re
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_VERSION_RE = re.compile(r"^19\.0\.\d+\.\d+\.\d+$")
_MODULE_NAME_RE = re.compile(r"^ohb_[a-z0-9_]+$")
_SKIP_DIRS = {".git", ".vendor", ".venv"}
_OWN_ADDONS_DIRS = {"addons/base", "addons/common", "addons/niche"}


def _parse_manifest(path: Path) -> dict | None:
    try:
        return ast.literal_eval(path.read_text())
    except (SyntaxError, ValueError):
        return None


def _is_own_module(path: Path, root: Path) -> bool:
    try:
        rel = path.relative_to(root)
    except ValueError:
        return False
    parts = rel.parts
    return len(parts) >= 3 and "/".join(parts[:2]) in _OWN_ADDONS_DIRS


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=_REPO_ROOT)
    args = ap.parse_args(argv)
    root: Path = args.root.resolve()

    errors: list[tuple[str, str]] = []
    total_own = 0
    total_all = 0

    for manifest_path in root.rglob("__manifest__.py"):
        skip = False
        for part in manifest_path.parts:
            if part in _SKIP_DIRS:
                skip = True
                break
        if skip:
            continue

        total_all += 1
        manifest = _parse_manifest(manifest_path)
        if manifest is None:
            errors.append((str(manifest_path), "cannot parse manifest"))
            continue

        license_val = manifest.get("license", "")

        if _is_own_module(manifest_path, root):
            total_own += 1
            module_name = manifest_path.parent.name

            if not _MODULE_NAME_RE.match(module_name):
                msg = f"module directory '{module_name}' does not match ^ohb_[a-z0-9_]+$"
                errors.append((str(manifest_path), msg))

            if license_val != "LGPL-3":
                errors.append(
                    (str(manifest_path), f"license is '{license_val}', expected 'LGPL-3'")
                )

            version = manifest.get("version", "")
            if not _VERSION_RE.match(version):
                errors.append(
                    (str(manifest_path), f"version '{version}' does not match 19.0.x.y.z")
                )

            if manifest.get("installable") is False:
                errors.append((str(manifest_path), "installable is False"))
        else:
            if license_val and license_val != "LGPL-3":
                msg = f"non-LGPL-3 license '{license_val}' in tree (possible vendored code)"
                errors.append((str(manifest_path), msg))

    for path, msg in errors:
        print(f"{path}: {msg}", file=sys.stderr)

    if errors:
        return 1

    print(f"check_manifests: {total_own} own module(s), {total_all} total, 0 issues")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
