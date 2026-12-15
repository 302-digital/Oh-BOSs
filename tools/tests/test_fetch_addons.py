"""Tests for tools/fetch_addons.py."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

_TOOL = Path(__file__).resolve().parent.parent / "fetch_addons.py"


def _run(manifest: Path, dest: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_TOOL), "--manifest", str(manifest), "--dest", str(dest)],
        capture_output=True,
        text=True,
    )


def _write_manifest(path: Path, repos: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for repo in repos:
        lines.append("[[repo]]")
        for k, v in repo.items():
            if isinstance(v, list):
                vals = ", ".join(f'"{x}"' for x in v)
                lines.append(f"{k} = [{vals}]")
            else:
                lines.append(f'{k} = "{v}"')
        lines.append("")
    path.write_text("\n".join(lines))


def test_bad_sha_fails(tmp_path):
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [
            {
                "name": "web",
                "url": "https://example.com/web.git",
                "branch": "19.0",
                "commit": "notasha",
                "modules": ["web_responsive"],
            }
        ],
    )
    result = _run(manifest, tmp_path / "dest")
    assert result.returncode != 0
    assert "40-hex" in result.stderr or "not a 40-hex" in result.stderr


def test_duplicate_name_fails(tmp_path):
    commit = "a" * 40
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [
            {"name": "web", "url": "u", "branch": "19.0", "commit": commit, "modules": ["m1"]},
            {"name": "web", "url": "u", "branch": "19.0", "commit": commit, "modules": ["m2"]},
        ],
    )
    result = _run(manifest, tmp_path / "dest")
    assert result.returncode != 0
    assert "duplicate" in result.stderr or "duplicate" in result.stdout or result.returncode != 0


def test_empty_modules_fails(tmp_path):
    commit = "b" * 40
    manifest_path = tmp_path / "vendor.toml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        f'[[repo]]\nname = "web"\nurl = "u"\nbranch = "19.0"\ncommit = "{commit}"\nmodules = []\n'
    )
    result = _run(manifest_path, tmp_path / "dest")
    assert result.returncode != 0


def _make_remote(tmp_path: Path, object_format: str) -> tuple[str, str]:
    remote = tmp_path / "remote.git"
    remote.mkdir()
    subprocess.run(
        ["git", "init", "--bare", f"--object-format={object_format}", str(remote)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "uploadpack.allowFilter", "true"],
        cwd=remote,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "uploadpack.allowAnySHA1InWant", "true"],
        cwd=remote,
        check=True,
        capture_output=True,
    )

    work = tmp_path / "work"
    work.mkdir()
    subprocess.run(
        ["git", "init", f"--object-format={object_format}", str(work)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "t@t.com"], cwd=work, check=True, capture_output=True
    )
    subprocess.run(["git", "config", "user.name", "T"], cwd=work, check=True, capture_output=True)
    subprocess.run(
        ["git", "remote", "add", "origin", f"file://{remote}"],
        cwd=work,
        check=True,
        capture_output=True,
    )

    module_dir = work / "web_responsive"
    module_dir.mkdir()
    (module_dir / "__manifest__.py").write_text(
        '{"name": "Web Responsive", "version": "19.0.1.0.0", "license": "LGPL-3", '
        '"depends": ["base"], "installable": True}'
    )
    (module_dir / "__init__.py").write_text("")
    (work / "LICENSE").write_text("LGPL-3.0-only\n")
    (work / "README.md").write_text("readme\n")

    subprocess.run(["git", "add", "."], cwd=work, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=work, check=True, capture_output=True)
    subprocess.run(
        ["git", "push", "origin", "HEAD:19.0"], cwd=work, check=True, capture_output=True
    )

    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=work,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    return f"file://{remote}", commit


@pytest.fixture
def local_remote(tmp_path):
    return _make_remote(tmp_path, "sha1")


@pytest.fixture
def local_remote_sha256(tmp_path):
    return _make_remote(tmp_path, "sha256")


def test_end_to_end_fetch(tmp_path, local_remote):
    url, commit = local_remote
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [
            {
                "name": "web",
                "url": url,
                "branch": "19.0",
                "commit": commit,
                "modules": ["web_responsive"],
            }
        ],
    )
    dest = tmp_path / "dest"
    result = _run(manifest, dest)
    assert result.returncode == 0, result.stderr

    assert (dest / "web" / "web_responsive" / "__manifest__.py").exists()
    assert (dest / "web" / "LICENSE").exists()
    assert not (dest / "web" / ".git").exists()
    assert not (dest / "web" / "README.md").exists()

    third_party = json.loads((dest / "THIRD_PARTY.json").read_text())
    assert len(third_party) == 1
    entry = third_party[0]
    assert entry["module"] == "web_responsive"
    assert entry["repo"] == "web"
    assert entry["commit"] == commit
    assert entry["license"] == "LGPL-3"
    assert entry["version"] == "19.0.1.0.0"


def test_commit_mismatch_fails(tmp_path, local_remote):
    url, commit = local_remote
    wrong_commit = "0" * 40
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [
            {
                "name": "web",
                "url": url,
                "branch": "19.0",
                "commit": wrong_commit,
                "modules": ["web_responsive"],
            }
        ],
    )
    dest = tmp_path / "dest"
    result = _run(manifest, dest)
    assert result.returncode != 0


def test_sha256_commit_accepted_by_manifest_check(tmp_path):
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [
            {
                "name": "az",
                "url": "file:///nonexistent",
                "branch": "19.0",
                "commit": "c" * 64,
                "modules": ["l10n_aze"],
            }
        ],
    )
    result = _run(manifest, tmp_path / "dest")
    assert result.returncode != 0
    assert "not a 40-hex" not in result.stderr


@pytest.mark.parametrize("commit", ["d" * 39, "d" * 41, "d" * 63, "d" * 65, "D" * 40])
def test_wrong_length_or_case_rejected(tmp_path, commit):
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [{"name": "x", "url": "u", "branch": "19.0", "commit": commit, "modules": ["m"]}],
    )
    result = _run(manifest, tmp_path / "dest")
    assert result.returncode != 0
    assert "64-hex SHA-256" in result.stderr


def test_end_to_end_fetch_sha256(tmp_path, local_remote_sha256):
    url, commit = local_remote_sha256
    assert len(commit) == 64
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [
            {
                "name": "web",
                "url": url,
                "branch": "19.0",
                "commit": commit,
                "modules": ["web_responsive"],
            }
        ],
    )
    dest = tmp_path / "dest"
    result = _run(manifest, dest)
    assert result.returncode == 0, result.stderr
    assert (dest / "web" / "web_responsive" / "__manifest__.py").exists()
    assert not (dest / "web" / ".git").exists()
    entry = json.loads((dest / "THIRD_PARTY.json").read_text())[0]
    assert entry["commit"] == commit


def test_sha256_commit_mismatch_fails(tmp_path, local_remote_sha256):
    url, _commit = local_remote_sha256
    manifest = tmp_path / "vendor.toml"
    _write_manifest(
        manifest,
        [
            {
                "name": "web",
                "url": url,
                "branch": "19.0",
                "commit": "0" * 64,
                "modules": ["web_responsive"],
            }
        ],
    )
    result = _run(manifest, tmp_path / "dest")
    assert result.returncode != 0
    assert not (tmp_path / "dest" / "web").exists()
