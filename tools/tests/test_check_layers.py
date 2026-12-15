"""Tests for tools/check_layers.py."""

import subprocess
import sys
from pathlib import Path

_TOOL = Path(__file__).resolve().parent.parent / "check_layers.py"


def _make_layers_toml(root: Path) -> None:
    (root / "image").mkdir(exist_ok=True)
    (root / "image" / "layers.toml").write_text(
        """\
[[layer]]
name = "base"
directory = "addons/base"
allow_same_layer = true
forbidden_depends = ["sale", "sale_*", "crm"]

[[layer]]
name = "common"
directory = "addons/common"
allow_same_layer = true
forbidden_depends = []

[[layer]]
name = "niche"
directory = "addons/niche"
allow_same_layer = false
forbidden_depends = []
"""
    )


def _make_module(layer_dir: Path, name: str, depends: list[str]) -> None:
    module_dir = layer_dir / name
    module_dir.mkdir(parents=True, exist_ok=True)
    deps = ", ".join(f'"{d}"' for d in depends)
    (module_dir / "__manifest__.py").write_text(
        f'{{"name": "{name}", "depends": [{deps}], "license": "LGPL-3", "version": "19.0.1.0.0"}}'
    )
    (module_dir / "__init__.py").write_text("")


def _run(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_TOOL), "--root", str(root)],
        capture_output=True,
        text=True,
    )


def test_clean_tree_exits_0(tmp_path):
    _make_layers_toml(tmp_path)
    result = _run(tmp_path)
    assert result.returncode == 0
    assert "0 issues" in result.stdout


def test_no_addons_dir_exits_0(tmp_path):
    _make_layers_toml(tmp_path)
    result = _run(tmp_path)
    assert result.returncode == 0


def test_valid_downward_dependency(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "base", "ohb_base", ["base"])
    _make_module(tmp_path / "addons" / "common", "ohb_common", ["ohb_base"])
    _make_module(tmp_path / "addons" / "niche", "ohb_niche", ["ohb_common", "ohb_base"])
    result = _run(tmp_path)
    assert result.returncode == 0
    assert "3 module(s)" in result.stdout


def test_upward_dependency_fails(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "common", "ohb_common", ["base"])
    _make_module(tmp_path / "addons" / "base", "ohb_base", ["ohb_common"])
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "higher layer" in result.stderr


def test_niche_to_niche_fails(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "niche", "ohb_niche_a", ["base"])
    _make_module(tmp_path / "addons" / "niche", "ohb_niche_b", ["ohb_niche_a"])
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "same layer" in result.stderr


def test_forbidden_external_dep_fails(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "base", "ohb_base", ["sale"])
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "forbidden external module" in result.stderr


def test_forbidden_external_dep_wildcard_fails(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "base", "ohb_base", ["sale_management"])
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "forbidden external module" in result.stderr


def test_duplicate_module_name_fails(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "base", "ohb_dup", ["base"])
    _make_module(tmp_path / "addons" / "common", "ohb_dup", ["ohb_dup"])
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "already declared" in result.stderr


def test_undeclared_layer_dir_fails(tmp_path):
    _make_layers_toml(tmp_path)
    extra = tmp_path / "addons" / "unknown"
    extra.mkdir(parents=True)
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "not a declared layer" in result.stderr


def test_bad_manifest_fails(tmp_path):
    _make_layers_toml(tmp_path)
    module_dir = tmp_path / "addons" / "base" / "ohb_bad"
    module_dir.mkdir(parents=True)
    (module_dir / "__manifest__.py").write_text("this is not valid python {{")
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "cannot parse manifest" in result.stderr


def test_common_allows_same_layer(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "common", "ohb_common_a", ["base"])
    _make_module(tmp_path / "addons" / "common", "ohb_common_b", ["ohb_common_a"])
    result = _run(tmp_path)
    assert result.returncode == 0


def test_nested_module_fails(tmp_path):
    _make_layers_toml(tmp_path)
    nested = tmp_path / "addons" / "base" / "group" / "ohb_deep"
    nested.mkdir(parents=True)
    (nested / "__manifest__.py").write_text(
        '{"name": "ohb_deep", "depends": ["base"], "license": "LGPL-3", "version": "19.0.1.0.0"}'
    )
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "module must sit directly under its layer directory" in result.stderr


def test_nested_module_alongside_valid_fails(tmp_path):
    _make_layers_toml(tmp_path)
    _make_module(tmp_path / "addons" / "base", "ohb_base", ["base"])
    nested = tmp_path / "addons" / "base" / "subgroup" / "ohb_nested"
    nested.mkdir(parents=True)
    (nested / "__manifest__.py").write_text(
        '{"name": "ohb_nested", "depends": ["base"], "license": "LGPL-3", "version": "19.0.1.0.0"}'
    )
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "module must sit directly under its layer directory" in result.stderr
