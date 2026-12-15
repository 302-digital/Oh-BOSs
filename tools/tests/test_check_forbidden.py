"""Tests for tools/check_forbidden.py.

Invented tokens (zorblat, xorvex, etc.) are used in place of real forbidden tokens.
A temporary hash file is created per test so the real forbidden.sha256 is not consulted.
"""

import hashlib
import subprocess
import sys
from pathlib import Path

_TOOL = Path(__file__).resolve().parent.parent / "check_forbidden.py"


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _make_hash_file(tmp_path: Path, tokens: list[str]) -> Path:
    lines = sorted(f"{len(t)}:{_sha256(t)}" for t in tokens)
    p = tmp_path / "test.sha256"
    p.write_text("\n".join(lines) + "\n")
    return p


def _run_scan(
    scan_root: Path, hash_file: Path, all_files: bool = True
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(_TOOL),
            "--root",
            str(scan_root),
            *(["--all-files"] if all_files else []),
            "--hash-file",
            str(hash_file),
        ],
        capture_output=True,
        text=True,
    )


def test_hash_command(tmp_path):
    result = subprocess.run(
        [sys.executable, str(_TOOL), "--hash", "zorblat"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    expected = f"7:{_sha256('zorblat')}"
    assert result.stdout.strip() == expected


def test_hash_command_lowercases(tmp_path):
    result_lower = subprocess.run(
        [sys.executable, str(_TOOL), "--hash", "zorblat"],
        capture_output=True,
        text=True,
    )
    result_upper = subprocess.run(
        [sys.executable, str(_TOOL), "--hash", "ZORBLAT"],
        capture_output=True,
        text=True,
    )
    assert result_lower.stdout.strip() == result_upper.stdout.strip()


def test_clean_tree_exits_0(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "readme.txt").write_text("hello world\n")
    hash_file = _make_hash_file(tmp_path, ["zorblat"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 0


def test_exact_match_in_content_fails(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "file.txt").write_text("this contains zorblat in it\n")
    hash_file = _make_hash_file(tmp_path, ["zorblat"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 1
    assert "forbidden token" in result.stderr
    assert "zorblat" not in result.stderr


def test_exact_match_uppercase_in_content_fails(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "file.txt").write_text("ZORBLAT is here\n")
    hash_file = _make_hash_file(tmp_path, ["zorblat"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 1


def test_embedded_token_in_longer_word_fails(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "file.txt").write_text("thezorblat is a longer word\n")
    hash_file = _make_hash_file(tmp_path, ["zorblat"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 1
    assert "forbidden token" in result.stderr


def test_short_token_no_window_match(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "file.txt").write_text("xorvex is here\n")
    hash_file = _make_hash_file(tmp_path, ["xorv"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 0


def test_short_token_exact_match_fails(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "file.txt").write_text("xorv appears here\n")
    hash_file = _make_hash_file(tmp_path, ["xorv"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 1


def test_forbidden_token_in_path_fails(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    forbidden_file = scan_root / "zorblat_config.txt"
    forbidden_file.write_text("innocent content\n")
    hash_file = _make_hash_file(tmp_path, ["zorblat"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 1


def test_allowlist_suppresses_path(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    allowed_dir = scan_root / "addons" / "mod" / "i18n"
    allowed_dir.mkdir(parents=True)
    (allowed_dir / "az.po").write_text("zorblat content\n")
    hash_file = _make_hash_file(tmp_path, ["zorblat"])
    allow_file = tmp_path / "allow.txt"
    allow_file.write_text("addons/*/i18n/*\n")
    result = subprocess.run(
        [
            sys.executable,
            str(_TOOL),
            "--root",
            str(scan_root),
            "--all-files",
            "--hash-file",
            str(hash_file),
            "--allow-file",
            str(allow_file),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0


def test_non_ascii_fails(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "file.py").write_bytes("# comment with \xc3\xa9\n".encode())
    hash_file = _make_hash_file(tmp_path, [])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 1
    assert "non-ASCII" in result.stderr


def test_non_ascii_allowlisted_path_ok(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    allowed_dir = scan_root / "addons" / "mod" / "i18n"
    allowed_dir.mkdir(parents=True)
    (allowed_dir / "az.po").write_bytes("# \xc3\xa9\n".encode())
    hash_file = _make_hash_file(tmp_path, [])
    allow_file = tmp_path / "allow.txt"
    allow_file.write_text("addons/*/i18n/*\n")
    result = subprocess.run(
        [
            sys.executable,
            str(_TOOL),
            "--root",
            str(scan_root),
            "--all-files",
            "--hash-file",
            str(hash_file),
            "--allow-file",
            str(allow_file),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0


def test_plain_token_never_printed(tmp_path):
    scan_root = tmp_path / "repo"
    scan_root.mkdir()
    (scan_root / "file.txt").write_text("zorblat appears here\n")
    hash_file = _make_hash_file(tmp_path, ["zorblat"])
    result = _run_scan(scan_root, hash_file)
    assert result.returncode == 1
    assert "zorblat" not in result.stderr
    assert "zorblat" not in result.stdout
