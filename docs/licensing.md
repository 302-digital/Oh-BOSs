# Licensing

This is an engineering description of how licenses are handled in this project.
It is not legal advice.

## Own code

All source files authored in this repository are licensed under the
GNU Lesser General Public License, version 3 (LGPL-3).

See `LICENSE` for the LGPL-3 text and `COPYING` for the GPL-3 text, which
the LGPL-3 incorporates by reference.

## Third-party OCA modules

No OCA code is committed to this repository. Each module is fetched at build
time from its upstream GitHub repository at a specific pinned commit by
`tools/fetch_addons.py` using `image/vendor.toml`. The Azerbaijan chart of
accounts `l10n_aze` is not an OCA module but is vendored the same way.

The table below is derived from `image/vendor.toml` and the `license` field in
each module's `__manifest__.py` at the pinned commit.

### LGPL-3 modules

| Module | Upstream repo | Pinned commit | License |
|---|---|---|---|
| web_responsive | OCA/web | c7374a8c17a7764808a776cce2fe30976de5de3e | LGPL-3 |
| l10n_aze | 302-digital/odoo-l10n-az | 8693fda4ef33fa2c8d12314881d9af9c18f97ef24f2039a7f98466e59225503b (SHA-256) | LGPL-3 |

### AGPL-3 modules

| Module | Upstream repo | Pinned commit | License |
|---|---|---|---|
| mail_gateway | OCA/mail | 4de37a27106eec9d26d64cc3c7fea19b99038cb3 | AGPL-3 |
| mail_gateway_telegram | OCA/mail | 4de37a27106eec9d26d64cc3c7fea19b99038cb3 | AGPL-3 |
| document_knowledge | OCA/knowledge | ac36841cddcdbdd75955886a1ab2618e8add62b1 | AGPL-3 |
| document_page | OCA/knowledge | ac36841cddcdbdd75955886a1ab2618e8add62b1 | AGPL-3 |

## How the LGPL-3 / AGPL-3 split is honoured

AGPL-3 OCA modules are never committed to this repository. They are fetched
unmodified at image build time and placed under `/opt/ohb/oca/` in the final
image, retaining the upstream LICENSE files. The file
`/opt/ohb/THIRD_PARTY.json` in the image records the upstream repository URL
and the exact commit for each module so the corresponding source is
identifiable without ambiguity.

The image as a whole therefore contains AGPL-3 parts. Anyone who distributes
the built image or offers it as a network service must honour the AGPL-3 for
those parts: preserve the copyright and license notices, and make the
corresponding source available. The corresponding source is this public
repository at the branch tip used for the build, together with the upstream OCA
repositories at the pinned commits listed in `image/vendor.toml`.

Own modules that extend or build on an AGPL-3 module remain LGPL-3 as source
files but run as part of a combined work. Users who receive or access the
running system are entitled to the source under AGPL-3 terms for the combined
work.

## Hash-pinned Python packages

The packages in `image/requirements.txt` are installed with
`pip --require-hashes --no-deps`. Licenses are from PyPI metadata.

| Package | Version | License |
|---|---|---|
| anyio | 4.9.0 | MIT |
| cairocffi | 1.7.1 | BSD |
| cairosvg | 2.9.1 | LGPL-3.0-or-later |
| cffi | 1.16.0 | MIT |
| cssselect2 | 0.10.1 | BSD |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpx | 0.28.1 | BSD-3-Clause |
| lottie | 0.7.2 | AGPL-3.0-or-later |
| pycparser | 2.22 | BSD-3-Clause |
| python-telegram-bot | 22.8 | LGPL-3.0-only |
| sniffio | 1.3.1 | MIT or Apache-2.0 |
| tinycss2 | 1.5.1 | BSD |
| webencodings | 0.6.1 | BSD |
