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
tools/          build and check scripts, pytest suite for the tools
docs/           architecture, licensing, image maintenance notes
.github/        CI workflow
```

## License

Own code is licensed under the GNU Lesser General Public License, version 3.
See LICENSE (LGPL-3) and COPYING (GPL-3, incorporated by reference).

Third-party OCA modules are fetched at build time from their upstream repositories under their
own licenses (LGPL-3 or AGPL-3); they are not committed to this repository. See docs/licensing.md
and the THIRD_PARTY.json file produced at build time.

## Status

Early foundation. No product features yet.
