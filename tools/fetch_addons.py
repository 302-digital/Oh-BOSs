#!/usr/bin/env python3
"""Fetch third-party Odoo addons specified in a vendor manifest into a destination directory.

Usage:
    tools/fetch_addons.py --manifest image/vendor.toml --dest <dir>

Output layout:
    <dest>/<repo-name>/<module>/
    <dest>/<repo-name>/LICENSE
    <dest>/THIRD_PARTY.json
"""

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


def _run(cmd: list[str], cwd: Path) -> str:
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"command {cmd} failed:\n{res.stderr.strip()}")
    return res.stdout.strip()


def _load_manifest(path: Path) -> list[dict]:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    repos = data.get("repo", [])
    names = [r["name"] for r in repos]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise SystemExit(f"duplicate repo names: {sorted(dupes)}")
    for repo in repos:
        commit = repo.get("commit", "")
        if not _SHA_RE.match(commit):
            raise SystemExit(
                f"repo '{repo['name']}': commit '{commit}' is not a 40-hex SHA-1 "
                "or a 64-hex SHA-256"
            )
        if not repo.get("modules"):
            raise SystemExit(f"repo '{repo['name']}': modules list is empty")
    return repos


def _read_manifest_field(path: Path, field: str) -> str:
    try:
        data = ast.literal_eval(path.read_text())
        return str(data.get(field, ""))
    except (SyntaxError, ValueError):
        return ""


def _fetch_repo(repo: dict, dest: Path) -> list[dict]:
    name = repo["name"]
    url = repo["url"]
    commit = repo["commit"]
    modules = repo["modules"]
    repo_dest = dest / name

    if repo_dest.exists():
        shutil.rmtree(repo_dest)
    repo_dest.mkdir(parents=True)

    try:
        object_format = "sha256" if len(commit) == 64 else "sha1"
        _run(["git", "init", "-q", f"--object-format={object_format}"], repo_dest)
        _run(["git", "remote", "add", "origin", url], repo_dest)
        _run(["git", "sparse-checkout", "init", "--cone"], repo_dest)
        _run(["git", "sparse-checkout", "set", *modules], repo_dest)
        _run(
            ["git", "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit],
            repo_dest,
        )
        _run(["git", "checkout", "-q", "FETCH_HEAD"], repo_dest)

        head = _run(["git", "rev-parse", "HEAD"], repo_dest)
        if head != commit:
            raise SystemExit(f"repo '{name}': HEAD is {head}, expected {commit}")

        missing = [m for m in modules if not (repo_dest / m / "__manifest__.py").exists()]
        if missing:
            raise SystemExit(f"repo '{name}': modules missing __manifest__.py: {missing}")

        shutil.rmtree(repo_dest / ".git")
        for item in list(repo_dest.iterdir()):
            if item.name in modules or item.name in {"LICENSE", "COPYING"}:
                continue
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()

        records = []
        for module in modules:
            mpath = repo_dest / module / "__manifest__.py"
            records.append(
                {
                    "module": module,
                    "repo": name,
                    "url": url,
                    "commit": commit,
                    "license": _read_manifest_field(mpath, "license"),
                    "version": _read_manifest_field(mpath, "version"),
                }
            )
        return records

    except (RuntimeError, SystemExit) as exc:
        shutil.rmtree(repo_dest, ignore_errors=True)
        raise SystemExit(str(exc)) from None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--manifest", required=True, type=Path, help="path to vendor.toml")
    ap.add_argument("--dest", required=True, type=Path, help="destination directory")
    args = ap.parse_args(argv)

    repos = _load_manifest(args.manifest)
    args.dest.mkdir(parents=True, exist_ok=True)

    all_records: list[dict] = []
    failed: list[str] = []

    for repo in repos:
        try:
            records = _fetch_repo(repo, args.dest)
            all_records.extend(records)
            print(f"fetched {repo['name']}: {len(records)} module(s)")
        except SystemExit as exc:
            print(str(exc), file=sys.stderr)
            failed.append(repo["name"])

    third_party = args.dest / "THIRD_PARTY.json"
    third_party.write_text(json.dumps(all_records, indent=2) + "\n")

    checksum = hashlib.sha256(third_party.read_bytes()).hexdigest()
    print(f"THIRD_PARTY.json: {len(all_records)} entries, sha256={checksum[:16]}")

    if failed:
        print(f"FAILED: {failed}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
