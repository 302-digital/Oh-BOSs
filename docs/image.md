# Image

## Build stages

The image is built from `image/Dockerfile` with the repository root as the
build context. It has two stages.

**fetch** stage: based on `python:3.12-slim-bookworm` (pinned by digest),
with `git` installed. The base image digest pins the Debian release; git is
pinned to the 2.39 series (`1:2.39.*`) so security updates within that series
are picked up without breaking the build when Debian replaces the exact package
revision. Runs `tools/fetch_addons.py` to clone each OCA repo at its pinned
commit using sparse checkout, verifies the HEAD SHA, removes the `.git`
directories, and writes `/out/oca/THIRD_PARTY.json`. The result is a clean set
of module directories with no git history.

**final** stage: based on `odoo:19.0` (pinned by digest). Installs
hash-pinned Python packages from `image/requirements.txt` into
`/opt/ohb/pylib` (a separate target, not the system site-packages, to avoid
overriding packages the base image already ships). Copies OCA modules from the
fetch stage and own modules from the build context. Copies `image/odoo.conf`
to `/etc/odoo/odoo.conf`. Keeps `THIRD_PARTY.json` at `/opt/ohb/THIRD_PARTY.json`.
Runs as UID 100 (the `odoo` user in the base image), expressed as a numeric ID
so it is unambiguous to container runtimes and Kubernetes `runAsNonRoot`.

## What is pinned and where

| Item | Location |
|---|---|
| Fetch-stage base image digest | `FROM python:3.12-slim-bookworm@sha256:...` in `image/Dockerfile` |
| git version series | `git=1:2.39.*` in the fetch stage `RUN apt-get install` in `image/Dockerfile` |
| Final-stage base image digest | `FROM odoo:19.0@sha256:...` in `image/Dockerfile` |
| OCA repo commits | `commit` field in each `[[repo]]` block of `image/vendor.toml` |
| Python package hashes | `--hash` lines in `image/requirements.txt` |
| kubeconform version and sha256 | `lint` job in `.github/workflows/ci.yml` |
| hadolint version and sha256 | `lint` job in `.github/workflows/ci.yml` |
| actionlint version and sha256 | `lint` job in `.github/workflows/ci.yml` |
| gitleaks version and sha256 | `checks` job in `.github/workflows/ci.yml` |
| GitHub Actions commit SHAs | `uses:` lines in `.github/workflows/ci.yml` |

## Bumping pins

### Base images

1. Pull the new tag: `docker pull python:3.12-slim-bookworm` (or `odoo:19.0`).
2. Get the digest:
   `docker inspect --format '{{index .RepoDigests 0}}' python:3.12-slim-bookworm`
3. Update the `FROM ... @sha256:` line in `image/Dockerfile`.
4. Build and test locally (see below) to confirm the new base works.

### OCA commits

1. Find the new commit on the upstream `19.0` branch of the relevant repo.
2. Update the `commit` field in `image/vendor.toml`. A 40-hex id is fetched as
   SHA-1, a 64-hex id as SHA-256; the repository's object format must match.
3. Check the module's `external_dependencies.python` in its manifest; if the
   required Python packages or their versions changed, update
   `image/requirements.txt` accordingly.
4. Build and test locally.

### Python packages

1. Find the new version on PyPI.
2. Download the wheel or sdist for each target platform:
   `pip download --no-deps -d /tmp/pkgs <package>==<version>`
3. Compute the sha256 of each file: `sha256sum /tmp/pkgs/*`
4. Update the version and `--hash` lines in `image/requirements.txt`.

### CI tool binaries (hadolint, actionlint, kubeconform, gitleaks)

1. Find the new release on GitHub.
2. Download the Linux x86_64 binary or archive to a temporary directory.
3. Compute the sha256: `sha256sum <file>`
4. Update the version string and sha256 in the matching step in
   `.github/workflows/ci.yml`.

### GitHub Actions

1. Find the new release tag on the action's repository releases page.
2. The releases page shows the commit SHA the tag points to.
3. Update the `uses: actions/...@SHA  # vX.Y.Z` line in
   `.github/workflows/ci.yml`.

## Building and testing locally

```
make image   # builds ohb:dev from the current source
make test    # runs tools/run_tests.sh ohb:dev against a throwaway postgres
```

Requirements: Docker, GNU make. The test script starts and removes its own
postgres container; no external database is needed.

For a quick build without running tests:

```
docker build -f image/Dockerfile -t ohb:dev .
```

## Environment variables

The official Odoo entrypoint reads the database connection from environment
variables. Pass them with `-e` when running the container:

| Variable | Description | Default |
|---|---|---|
| HOST | PostgreSQL host | `db` |
| PORT | PostgreSQL port | `5432` |
| USER | PostgreSQL user | `odoo` |
| PASSWORD | PostgreSQL password | (none) |

## Registry

CI publishes the tested image to `ghcr.io/302-digital/oh-boss`, tagged with the
full commit sha of the build and never `latest`. Publishing happens only for
pushes to `main` and manual `workflow_dispatch` runs in the
`302-digital/Oh-BOSs` repository, never for pull requests or forks. The
`publish` job receives the exact image the tests ran against (saved as a
short-lived artifact, its image id compared after loading), skips the push if
the tag already exists, and writes the tag and digest to the job summary.
Images are linux/amd64 only. See [deploy.md](deploy.md) for package visibility
and how a stand consumes the image.

The image sets `OHB_REVISION` to the build revision; the deployment uses it to
decide when to upgrade modules. The CI step "Print image user" prints `id` for
the image user, which the deployment manifests mirror in `runAsUser`,
`runAsGroup` and `fsGroup`.
