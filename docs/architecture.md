# Architecture

## Three layers

The add-ons tree has three layers. The rule is simple: dependencies only go
downward. A module in a higher layer may depend on modules in lower layers, but
never the other way around.

```
addons/niche/   layer 3 - niche packs
addons/common/  layer 2 - everything any shop needs
addons/base/    layer 1 - Odoo core extensions and infrastructure
```

**base** knows nothing about trade or niches. It may extend Odoo core (the
built-in `base` module and similar), provide infrastructure shared by all
shops, and define the country pack. It must not depend on sale, crm, stock,
website_sale, or mail_gateway modules. The full list of forbidden external
dependencies is in `image/layers.toml` under `forbidden_depends` for the base
layer.

**common** holds everything any shop needs regardless of niche: a Telegram bot
integration, a generic product catalog, a wiki, a storefront with cart and
order flow, an owner dashboard, branding support, roles, and the first-run
wizard. It depends only on base.

**niche** contains one Odoo data module per supported niche. Each niche pack
holds niche-specific product attributes, demo categories, wiki templates, a bot
personality, and a starting palette. Niche packs depend on common.

### Why niche packs may not depend on each other

A niche pack is an alternative install choice. The first-run wizard installs
exactly one. If pack A depended on pack B, installing A would force B to also
be installed, defeating the purpose of the selection. Niche packs are designed
to be mutually exclusive at runtime, so the dependency graph must reflect that.

## Adding a module to a layer

1. Create a directory under the appropriate layer, for example
   `addons/common/ohb_myfeature/`.
2. Add `__manifest__.py` with:
   - `"license": "LGPL-3"`
   - `"version": "19.0.1.0.0"` (or the next version in the sequence)
   - `"depends": [...]` listing only modules from the same layer or lower
   - `"installable": True`
3. Add `__init__.py` (may be empty).
4. Run `python3 tools/check_layers.py` and `python3 tools/check_manifests.py`
   to verify the new module passes all checks.

The module name must match the pattern `ohb_[a-z0-9_]+`. Both tools are also
run in CI under the `checks` job.

## How the layer check works

`image/layers.toml` declares the layers in order (index 0 is lowest):

```toml
[[layer]]
name = "base"
directory = "addons/base"
allow_same_layer = true
forbidden_depends = ["sale", "sale_*", ...]

[[layer]]
name = "common"
directory = "addons/common"
allow_same_layer = true
forbidden_depends = []

[[layer]]
name = "niche"
directory = "addons/niche"
allow_same_layer = false
forbidden_depends = []
```

`allow_same_layer = false` for niche enforces the no-cross-dependency rule.

`tools/check_layers.py` reads the TOML, discovers all `__manifest__.py` files
under each declared layer directory, parses the `depends` lists, and reports a
violation if:

- a module depends on something in a higher-indexed layer,
- a niche module depends on another niche module (`allow_same_layer = false`),
- a base module depends on a forbidden external module,
- the same module name appears in more than one layer, or
- a directory under `addons/` is not declared in `layers.toml`.

## Paths inside the image

```
/opt/ohb/addons/base/      own modules, layer 1
/opt/ohb/addons/common/    own modules, layer 2
/opt/ohb/addons/niche/     own modules, layer 3
/opt/ohb/oca/web/          OCA/web modules (web_responsive)
/opt/ohb/oca/mail/         OCA/mail modules (mail_gateway, mail_gateway_telegram)
/opt/ohb/oca/knowledge/    OCA/knowledge modules (document_knowledge, document_page)
/opt/ohb/oca/l10n_az/      Azerbaijan chart of accounts (l10n_aze, not an OCA module)
/opt/ohb/THIRD_PARTY.json  machine-readable source pointers (repo, commit, license)
/etc/odoo/odoo.conf        Odoo configuration with the addons_path
```

The `addons_path` in `odoo.conf` lists the seven project directories above.
Odoo appends its own core addons path automatically at startup.
