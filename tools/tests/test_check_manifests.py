"""Tests for tools/check_manifests.py."""

import subprocess
import sys
from pathlib import Path

_TOOL = Path(__file__).resolve().parent.parent / "check_manifests.py"


def _run(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_TOOL), "--root", str(root)],
        capture_output=True,
        text=True,
    )


def _write_manifest(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def _own_manifest(root: Path, layer: str, name: str, **overrides) -> Path:
    defaults = {
        "name": name,
        "license": "LGPL-3",
        "version": "19.0.1.0.0",
        "installable": True,
        "depends": ["base"],
    }
    defaults.update(overrides)

    def _fmt(v):
        if isinstance(v, bool):
            return str(v)
        if isinstance(v, list):
            return "[" + ", ".join(f'"{x}"' for x in v) + "]"
        return f'"{v}"'

    body = ", ".join(f'"{k}": {_fmt(v)}' for k, v in defaults.items())
    path = root / "addons" / layer / name / "__manifest__.py"
    _write_manifest(path, "{" + body + "}")
    return path


def test_empty_tree_exits_0(tmp_path):
    result = _run(tmp_path)
    assert result.returncode == 0


def test_valid_own_manifest(tmp_path):
    _own_manifest(tmp_path, "base", "ohb_base")
    result = _run(tmp_path)
    assert result.returncode == 0
    assert "1 own module(s)" in result.stdout


def test_wrong_license_fails(tmp_path):
    _own_manifest(tmp_path, "base", "ohb_base", license="AGPL-3")
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "AGPL-3" in result.stderr


def test_bad_version_fails(tmp_path):
    _own_manifest(tmp_path, "base", "ohb_base", version="19.0.1.0")
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "version" in result.stderr


def test_installable_false_fails(tmp_path):
    _own_manifest(tmp_path, "base", "ohb_base", installable=False)
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "installable" in result.stderr


def test_bad_module_name_fails(tmp_path):
    _own_manifest(tmp_path, "base", "mymodule")
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "ohb_" in result.stderr


def test_vendored_non_lgpl_fails(tmp_path):
    vendor_path = tmp_path / "some_vendor" / "web_responsive" / "__manifest__.py"
    _write_manifest(
        vendor_path,
        '{"name": "Responsive", "license": "AGPL-3", "version": "19.0.1.0.0", "installable": True}',
    )
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "non-LGPL-3" in result.stderr


def test_bad_manifest_parse_fails(tmp_path):
    path = tmp_path / "addons" / "base" / "ohb_bad" / "__manifest__.py"
    _write_manifest(path, "not valid python {{{{")
    result = _run(tmp_path)
    assert result.returncode == 1
    assert "cannot parse" in result.stderr
