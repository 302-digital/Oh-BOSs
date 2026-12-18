# Oh BOSs

A Business Operating System for a small online shop with an AI assistant, managed from your
fingertips. The seller picks a country and a niche in a first-run wizard.

## Three layers

**base:** Odoo 19 Community Edition, the project's own container image, pinned OCA and Python
dependencies, the country pack (localization, currency, languages), and install paths. This
layer knows nothing about trade or niches.

**common:** what any shop needs regardless of niche: a Telegram bot, a catalog with generic
niche attributes, a wiki, a storefront with cart and order, an owner sales screen, branding,
roles, the first-run wizard, and an owner AI helper. Depends only on base.

**niche:** one Odoo data module per niche. Each niche pack holds niche-specific attributes,
categories, a demo catalog, wiki templates, a bot profile, and a starting palette. Depends on
common.

Dependencies only go downward: niche -> common -> base. A module never depends on a module from
a layer above its own, and niche packs never depend on each other. CI enforces this.

## Directory map

```
addons/base/    layer 1 Odoo modules
addons/common/  layer 2 Odoo modules
addons/niche/   layer 3 niche packs (one module per niche)
image/          Dockerfile, odoo.conf, vendored OCA pins, Python requirements
deploy/         Kustomize manifests and stand script for Kubernetes
tools/          build and check scripts, pytest suite for the tools
docs/           architecture, licensing, image maintenance notes
.github/        CI workflow
```

## Build and test locally

Prerequisites: Docker, Python 3.11+, `ruff`, `pytest`. `hadolint` and
`shellcheck` are optional but are enforced in CI.

```
make lint    # ruff, hadolint, shellcheck
make check   # pytest, check_layers, check_manifests, check_forbidden
make image   # docker build -t ohb:dev
make test    # run_tests.sh against the built image
```

To try the image against a local postgres container, substitute real
credentials for the placeholder values:

```
docker network create ohb-local

docker run -d --name ohb-db --network ohb-local \
  -e POSTGRES_USER=odoo \
  -e POSTGRES_PASSWORD=change_this_password \
  -e POSTGRES_DB=postgres \
  postgres:16

docker run --rm --name ohb --network ohb-local \
  -e HOST=ohb-db \
  -e USER=odoo \
  -e PASSWORD=change_this_password \
  -p 8069:8069 \
  ohb:dev
```

Stop and remove the containers with `docker rm -f ohb ohb-db` and remove
the network with `docker network rm ohb-local` when done.

## Continuous integration

CI runs on every pull request, every push to `main` and on manual dispatch. Four jobs run on
`ubuntu-24.04`:

**lint** -- ruff check and format, hadolint on `image/Dockerfile`, shellcheck
on `tools/*.sh` and `deploy/` scripts, actionlint on the workflow itself,
kubeconform on the rendered manifests. All tools are downloaded
at pinned versions with sha256 verification.

**checks** -- pytest suite for the tool scripts, then `check_layers`,
`check_manifests`, and `check_forbidden`. Ends with a full-history gitleaks
scan for leaked secrets.

**image** -- runs only after lint and checks pass. Builds the Docker image,
runs `tools/run_tests.sh` (installs OCA modules, runs own module tests), and
uploads the Odoo logs as a build artifact. On pushes to `main` and manual
runs, the tested image is saved for the next job.

**publish** -- runs only for non-PR events in the upstream repository. Loads the
tested image, verifies its id, and pushes it to GHCR tagged with the commit sha
unless that tag already exists.

## Documentation

- [CONTRIBUTING.md](CONTRIBUTING.md) -- language rules, layer rules, module
  conventions, how to run checks, PR expectations
- [docs/architecture.md](docs/architecture.md) -- the three layers, how to add
  a module, how the layer check works, paths in the image
- [docs/licensing.md](docs/licensing.md) -- LGPL-3/AGPL-3 split, third-party
  module table, Python package licenses
- [docs/deploy.md](docs/deploy.md) -- Kubernetes deployment contract, first install,
  upgrades, ArgoCD and kubectl paths, registry
- [docs/image.md](docs/image.md) -- build stages, what is pinned, how to bump
  each pin, how to build locally, database environment variables
- [docs/country-packs.md](docs/country-packs.md) -- country pack contract and API, how to
  add a country, Azerbaijan pack sources

## License

Own code is licensed under the GNU Lesser General Public License, version 3.
See LICENSE (LGPL-3) and COPYING (GPL-3, incorporated by reference).

Third-party OCA modules are fetched at build time from their upstream repositories under their
own licenses (LGPL-3 or AGPL-3); they are not committed to this repository. See docs/licensing.md
and the THIRD_PARTY.json file produced at build time.

## Status

Early foundation. No product features yet.
