#!/usr/bin/env python3
"""Validate layer dependency constraints defined in image/layers.toml."""

import argparse
import ast
import sys
from fnmatch import fnmatch
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_config(root: Path) -> list[dict]:
    import tomllib

    with open(root / "image" / "layers.toml", "rb") as fh:
        return tomllib.load(fh)["layer"]


def _parse_manifest(path: Path) -> dict | None:
    try:
        return ast.literal_eval(path.read_text())
    except (SyntaxError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=_REPO_ROOT)
    args = ap.parse_args(argv)
    root: Path = args.root.resolve()

    layers = _load_config(root)
    layer_index: dict[str, int] = {lay["name"]: i for i, lay in enumerate(layers)}
    layer_allow_same: dict[str, bool] = {lay["name"]: lay["allow_same_layer"] for lay in layers}
    layer_forbidden: dict[str, list[str]] = {
        lay["name"]: lay["forbidden_depends"] for lay in layers
    }

    module_layer: dict[str, str] = {}
    errors: list[tuple[str, str]] = []

    declared_layer_dirs: set[str] = {Path(lay["directory"]).name for lay in layers}
    addons_dir = root / "addons"
    if addons_dir.exists():
        for item in addons_dir.iterdir():
            if item.is_dir() and item.name not in declared_layer_dirs:
                errors.append((str(item), "directory is not a declared layer"))

    for lay in layers:
        layer_dir = root / lay["directory"]
        if not layer_dir.exists():
            continue
        for manifest_path in layer_dir.rglob("__manifest__.py"):
            rel = manifest_path.relative_to(layer_dir)
            if len(rel.parts) != 2:
                errors.append(
                    (str(manifest_path), "module must sit directly under its layer directory")
                )
                continue
            name = rel.parts[0]
            if name in module_layer:
                prev = module_layer[name]
                errors.append(
                    (str(manifest_path), f"module '{name}' already declared in layer '{prev}'")
                )
            else:
                module_layer[name] = lay["name"]

    for lay in layers:
        layer_dir = root / lay["directory"]
        if not layer_dir.exists():
            continue
        lay_name = lay["name"]
        lay_idx = layer_index[lay_name]
        for module_dir in layer_dir.iterdir():
            if not module_dir.is_dir():
                continue
            manifest_path = module_dir / "__manifest__.py"
            if not manifest_path.exists():
                continue
            manifest = _parse_manifest(manifest_path)
            if manifest is None:
                errors.append((str(manifest_path), "cannot parse manifest"))
                continue
            for dep in manifest.get("depends", []):
                if dep in module_layer:
                    dep_layer = module_layer[dep]
                    dep_idx = layer_index[dep_layer]
                    if dep_idx > lay_idx:
                        msg = f"depends on '{dep}' in higher layer '{dep_layer}'"
                        errors.append((str(manifest_path), msg))
                    elif dep_idx == lay_idx and not layer_allow_same[lay_name]:
                        msg = f"depends on '{dep}' in same layer (not allowed for '{lay_name}')"
                        errors.append((str(manifest_path), msg))
                else:
                    for pattern in layer_forbidden[lay_name]:
                        if fnmatch(dep, pattern):
                            msg = f"depends on forbidden external module '{dep}'"
                            errors.append((str(manifest_path), msg))
                            break

    for path, msg in errors:
        print(f"{path}: {msg}", file=sys.stderr)

    if errors:
        return 1

    total = len(module_layer)
    print(f"check_layers: {total} module(s) checked, 0 issues")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
