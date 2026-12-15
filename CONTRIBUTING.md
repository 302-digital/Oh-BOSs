# Contributing

## Language

Everything in this repository is English-only: identifiers, commit messages,
pull request titles and bodies, documentation, CI step names, and log messages.
The only exception is user-facing product text that belongs in translation files
(`.po`, `.pot`) or in Odoo data XML with an explicit `lang` attribute.

## Code comments

Avoid them. A comment is justified only when the reason for a decision cannot
be understood from the code itself. Explain the why, not the what.

## Layers

The add-ons tree has three layers. Dependencies only go downward.

```
addons/base/    layer 1 -- knows nothing about trade or niches
addons/common/  layer 2 -- depends only on base
addons/niche/   layer 3 -- depends only on common; packs do not depend on each other
```

Rules enforced by `tools/check_layers.py` via `image/layers.toml`:

- A module never depends on a module from a higher layer.
- Niche packs never depend on each other. They are alternative choices selected
  in the first-run wizard; only one is active at a time.
- Base modules may not depend on trade-domain externals (sale, crm, stock,
  website_sale, mail_gateway, and similar). The full forbidden list is in
  `image/layers.toml` under `forbidden_depends` for the base layer.
- A lower layer is never changed for the sake of a single niche or country.

## Module conventions

Checked by `tools/check_manifests.py`:

- Module directory name must match `ohb_[a-z0-9_]+`.
- `license` must be `"LGPL-3"`.
- `version` must match `19.0.x.y.z`.
- `installable` must not be explicitly set to `False`.
- No manifest in the git tree may declare a non-LGPL-3 license (guards against
  accidentally committing OCA code).

## Licensing

Own code is LGPL-3. See `LICENSE` and `COPYING`.

Third-party OCA modules are never committed to this repository. They are
fetched at build time by pinned commit SHA via `image/vendor.toml`. See
`docs/licensing.md` for the full table.

## Secrets and forbidden tokens

No secrets, no credentials, no names of private organisations or people, and
no internal hostnames may appear anywhere in the repository.

`tools/check_forbidden.py` guards against accidental leaks by hashing
lower-cased tokens and comparing them to a list of known hashes in
`tools/forbidden.sha256`. The plain tokens are never stored in the repo.

If the tool reports a false positive:

1. Add a path glob to `tools/forbidden_allow.txt` (one glob per line, comments
   with `#`). Paths are matched relative to the repository root.
2. If the false positive is a token that must appear legitimately, compute its
   hash with `python3 tools/check_forbidden.py --hash <token>` and add a
   comment in the allowlist explaining why it is safe.

Non-ASCII characters outside translation and data files are also rejected by
the same tool, enforcing the English-only rule at the character level.

## Running checks locally

```
make lint    # ruff, hadolint (if installed), shellcheck (if installed)
make check   # pytest, check_layers, check_manifests, check_forbidden
make image   # docker build
make test    # run_tests.sh against the built image
```

Python 3.11 or later is required. Install `ruff` and `pytest` with pip.
`hadolint` and `shellcheck` are optional for `make lint` but are enforced in CI.

## Pull requests

- One topic per pull request.
- All CI jobs must be green before merging.
- Commit messages follow the same English-only rule and describe the reason for
  the change, not just what changed.
