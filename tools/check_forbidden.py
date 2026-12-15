#!/usr/bin/env python3
"""Guard tracked files against forbidden tokens and non-ASCII characters.

Forbidden token hashes are stored in tools/forbidden.sha256 as length:sha256hex lines
so the plain tokens never appear in this repository.

Usage:
    tools/check_forbidden.py                # scan git-tracked files
    tools/check_forbidden.py --all-files    # walk the tree instead of git ls-files
    tools/check_forbidden.py --hash TOKEN   # print length:sha256 for a token
"""

import argparse
import hashlib
import re
import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_HASH_FILE = _SCRIPT_DIR / "forbidden.sha256"
_ALLOW_FILE = _SCRIPT_DIR / "forbidden_allow.txt"
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SKIP_DIRS = {".git", ".vendor", ".venv"}


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _load_hashes(hash_file: Path | None = None) -> dict[int, set[str]]:
    path = hash_file or _HASH_FILE
    result: dict[int, set[str]] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        length_str, digest = line.split(":", 1)
        result.setdefault(int(length_str), set()).add(digest)
    return result


def _load_allowlist(allow_file: Path | None = None) -> list[str]:
    path = allow_file or _ALLOW_FILE
    if not path.exists():
        return []
    return [
        ln.strip()
        for ln in path.read_text().splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]


def _is_allowed(rel: str, globs: list[str]) -> bool:
    return any(fnmatch(rel, g) for g in globs)


def _is_binary(path: Path) -> bool:
    try:
        return b"\x00" in path.read_bytes()[:8192]
    except OSError:
        return True


def _check_token(token: str, hashes: dict[int, set[str]]) -> str | None:
    n = len(token)
    if n in hashes and _sha256(token) in hashes[n]:
        return _sha256(token)
    for length, digests in hashes.items():
        if length < 5 or length >= n:
            continue
        for i in range(n - length + 1):
            window = token[i : i + length]
            h = _sha256(window)
            if h in digests:
                return h
    return None


def _list_files(root: Path, all_files: bool) -> list[Path]:
    if not all_files:
        try:
            out = subprocess.run(
                ["git", "ls-files"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            return [root / p for p in out.splitlines() if p]
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
    files: list[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        skip = False
        for part in p.relative_to(root).parts:
            if part in _SKIP_DIRS:
                skip = True
                break
        if not skip:
            files.append(p)
    return files


def cmd_hash(token: str) -> int:
    lower = token.lower()
    print(f"{len(lower)}:{_sha256(lower)}")
    return 0


def cmd_scan(
    root: Path,
    all_files: bool,
    hash_file: Path | None = None,
    allow_file: Path | None = None,
) -> int:
    hashes = _load_hashes(hash_file)
    allowlist = _load_allowlist(allow_file)
    files = _list_files(root, all_files)
    errors = 0

    for path in files:
        try:
            rel = str(path.relative_to(root))
        except ValueError:
            rel = str(path)

        if _is_binary(path) or _is_allowed(rel, allowlist):
            continue

        path_tokens = _TOKEN_RE.findall(rel.lower())
        for tok in path_tokens:
            hit = _check_token(tok, hashes)
            if hit:
                print(f"{rel}:0: forbidden token (hash prefix {hit[:8]})", file=sys.stderr)
                errors += 1
                break

        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue

        for lineno, line in enumerate(lines, 1):
            for ch in line:
                if ord(ch) > 127:
                    print(f"{rel}:{lineno}: non-ASCII character", file=sys.stderr)
                    errors += 1
                    break

            lower_line = line.lower()
            for tok in _TOKEN_RE.findall(lower_line):
                hit = _check_token(tok, hashes)
                if hit:
                    print(
                        f"{rel}:{lineno}: forbidden token (hash prefix {hit[:8]})",
                        file=sys.stderr,
                    )
                    errors += 1
                    break

    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--root", type=Path, default=_SCRIPT_DIR.parent)
    ap.add_argument("--all-files", action="store_true", help="walk tree instead of git ls-files")
    ap.add_argument("--hash", metavar="TOKEN", help="print length:sha256 for TOKEN and exit")
    ap.add_argument("--hash-file", type=Path, default=None, help=argparse.SUPPRESS)
    ap.add_argument("--allow-file", type=Path, default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.hash:
        return cmd_hash(args.hash)

    return cmd_scan(args.root.resolve(), args.all_files, args.hash_file, args.allow_file)


if __name__ == "__main__":
    raise SystemExit(main())
