# Brand

Module: `ohb_brand` (common layer). Depends on `web` and `web_responsive` only.

## What it does

- Keeps the shop's brand on the company: name, logo, app icon and four seed colours.
- Derives a full set of 12 colour tokens from the four seeds and guarantees readable contrast.
- Applies the tokens to the back office (navbar, buttons, links, active states, app menu of
  `web_responsive`), the login page and every bundle that includes `web._assets_primary_variables`.
- Uses the shop name for the browser tab title, dialog titles, the login page and the installed app
  (web manifest); serves the app icon in 32, 180, 192 and 512 px; removes Odoo promotion links from the
  login page, the user menu (`support`, `odoo_account`) and `web.brand_promotion_message`.
- Ships Noto Sans (Latin, Cyrillic, Georgian) as the interface font.
- Adds a "Brand" app to Settings: name, logo, "show logo in the top bar", icon, preset, four colours,
  contrast warnings and "Reset to default".

Multi-company rule: the brand belongs to the main company (`base.main_company`, or the first company if that
record is missing); everything reads it from there and Settings always edits it, whichever company the user
has switched to.

Settings binds the brand fields through `res.config.settings.ohb_brand_company_id`, a stored many2one that
the server always sets to the main company on create and write (a submitted id is ignored). Because that
field is part of every save, the standard optimisation in `res.config.settings.create` drops brand values
that did not change, so saving any Settings page writes only the brand fields the user actually changed.

Fields on `res.company`:

| Field | Meaning |
|---|---|
| `ohb_brand_name` | Shop name; empty means "Oh BOSs" |
| `logo` | Standard Odoo company logo |
| `ohb_brand_icon` | Square app icon, PNG, JPEG or GIF (up to 1024 px); empty means the neutral mark. SVG and WebP are rejected with a `ValidationError`, because Odoo's image tools do not resize them |
| `ohb_brand_navbar_logo` | Show the logo in the top bar |
| `ohb_brand_primary`, `ohb_brand_secondary`, `ohb_brand_background`, `ohb_brand_text` | Seed colours, `#rrggbb`, trimmed and stored lower case on create and write |
| `ohb_brand_customized` | Set as soon as the colours are changed by anyone other than a niche starting palette |
| `ohb_brand_starting_palette_id` | The palette a niche pack applied, kept for reference |

Invalid colours (anything but `#rrggbb`) raise a `ValidationError` on the company and on presets.

## Tokens

| Token | Use | Derived from |
|---|---|---|
| `primary` | Navbar, primary buttons | `primary` seed, unchanged |
| `on-primary` | Text on `primary` | ink, white or black, whichever reads |
| `link` | Links, primary-coloured text | `primary`, pushed until it reads on page and card |
| `page` | Page background | `background` seed, unchanged |
| `card` | Views, cards, sheets | `page` mixed towards white (light page) or black (dark page) |
| `secondary` | Secondary buttons and surfaces | `secondary` seed, pushed until ink reads on it |
| `accent` | Hover surfaces, login card border | mix of `secondary` and `card` |
| `active-bg` | Selected rows and items | `primary` mixed into `card` |
| `active-text` | Text on `active-bg` | equals `ink` |
| `ink` | Body text, headings | `text` seed, pushed until it reads on page and card |
| `muted` | Secondary text | mix of `ink` and `page`, pushed until it reads |
| `control-border` | Input borders | mix of `ink` and `page`, pushed to UI contrast |

"Pushed" means mixed step by step towards black or white (away from the background) until the ratio holds.

## Contract for other modules (storefront and others)

CSS custom properties on `:root` in `web.assets_backend` and `web.assets_frontend`, one per token, plus an
`-rgb` variant with comma-separated channels for `rgba()`:

```css
color: var(--ohb-ink);
background: rgba(var(--ohb-primary-rgb), 0.1);
```

Full list: `--ohb-primary`, `--ohb-on-primary`, `--ohb-link`, `--ohb-page`, `--ohb-card`, `--ohb-secondary`,
`--ohb-accent`, `--ohb-active-bg`, `--ohb-active-text`, `--ohb-ink`, `--ohb-muted`, `--ohb-control-border`,
and each of them with `-rgb` appended.

SCSS variables `$ohb-<token>` (same 12 names) in every bundle that includes `web._assets_primary_variables`
(directly or through `web._assets_helpers`). Also available there: `$ohb-primary-hover`,
`$ohb-primary-active`, `$ohb-navbar-bg`, `$ohb-navbar-text`, `$ohb-navbar-hover`, `$ohb-navbar-active`,
`$ohb-font-families`.

Python helpers on `res.company` (all read through `sudo`, so any user may call them):

| Call | Returns |
|---|---|
| `company._ohb_brand_name()` | Shop name or "Oh BOSs" |
| `company._ohb_brand_seeds()` | `{"primary": "#rrggbb", "secondary": ..., "background": ..., "text": ...}` |
| `company._ohb_brand_tokens()` | `{token: "#rrggbb"}` for the 12 tokens |
| `env["res.company"]._ohb_brand_main_company()` | The company the brand is read from (sudo) |

Pure functions without a database: `odoo.addons.ohb_brand.models.brand_tokens` (`derive`, `audit`,
`adjustments`, `contrast`, `css_variables`, `scss_variables`, `TOKENS`, `PAIRS`).

`session_info` carries `ohb_brand = {"name": ..., "navbar_logo": url or false}` for the web client.

## Niche packs: starting palette

A niche pack ships a preset and applies it once, at install, while the owner has not chosen colours:

```xml
<odoo>
    <record id="palette_flowers" model="ohb.brand.palette">
        <field name="name">Flowers</field>
        <field name="primary_color">#7a1f5c</field>
        <field name="secondary_color">#f3e6ee</field>
        <field name="background_color">#fbf7f9</field>
        <field name="text_color">#2b1a24</field>
    </record>
    <data noupdate="1">
        <function model="res.company" name="_ohb_brand_apply_starting_palette"
                  eval="[ref('palette_flowers')]"/>
    </data>
</odoo>
```

`_ohb_brand_apply_starting_palette` is an `@api.model` method; the XML loader passes the evaluated list as
positional arguments, so it receives the palette id (a record works as well). A `<function>` inside
`noupdate="1"` runs only when the pack is installed, never on update. The method writes the colours only to
companies whose `ohb_brand_customized` is false, does not set that flag, and records the palette in
`ohb_brand_starting_palette_id`. Once the owner changes a colour (Settings, the wizard or any `write`), the
flag is set and later starting palettes are ignored.

## Public surface for the first-run wizard

| Task | How |
|---|---|
| Set name, logo, icon, navbar logo, colours | `company.write({...})` on the fields above (colours are normalised to lower case and validated) |
| List presets | `env["ohb.brand.palette"].search([])` (ordered by `sequence, id`; readable by every internal user) |
| Read a preset's colours | `palette._ohb_seeds()` |
| Apply a preset | `company.ohb_brand_apply_palette(palette)` (record or id; marks the brand customised) |
| Reset | `company.ohb_brand_reset()` |
| Live preview without saving | `env["res.company"].ohb_brand_preview({"primary": "#...", ...})` |

`ohb_brand_preview(seeds)` takes any subset of the four seeds, ignores missing or invalid values (the
default seed is used instead) and returns
`{"tokens": {token: "#rrggbb"}, "css": [str, ...], "warnings": [str, ...]}`. `css` holds ready declarations
such as `--ohb-primary: #3d5a80;` and `--ohb-primary-rgb: 61, 90, 128;` for all 12 tokens; put them in the
`style` of a preview container and everything inside that uses `var(--ohb-*)` follows. The warnings are the
same translated sentences Settings shows. Nothing is written.

## Contrast rules

Ratios follow WCAG 2.1 relative luminance. Text pairs need 4.5:1, UI pairs need 3:1.

| Foreground | Background | Ratio |
|---|---|---|
| `ink` | `page`, `card`, `secondary`, `accent` | 4.5 |
| `muted` | `page`, `card` | 4.5 |
| `link` | `page`, `card` | 4.5 |
| `on-primary` | `primary` | 4.5 |
| `active-text` | `active-bg` | 4.5 |
| `control-border` | `page`, `card` | 3.0 |

`derive()` always satisfies these pairs (tests check hostile seeds and 500 random sets). When a seed had to be
adjusted, `adjustments()` reports it and Settings shows a warning: the text colour against the background,
the primary colour against cards, the secondary colour against the (possibly adjusted) text. A text colour
that had to be darkened can therefore also produce a secondary warning.

The navbar text keeps at least 4.5:1 against the navbar background, hover and active backgrounds in both
navbar styles (see below).

## Asset mechanism

`palette.scss` holds the neutral tokens as `!default` and is prepended to `web._assets_primary_variables`,
followed by our mapping `primary_variables.scss`, which sets Odoo and `web_responsive` variables from the
tokens. The current tokens are written as SCSS into an `ir.attachment` served at
`/_custom/ohb_brand/brand-<hash>.scss`; an `ir.asset` record (`ohb_brand.brand_scss_asset`, directive
`after palette.scss`) puts it into the same bundle. The order is: `palette.scss`, the generated file, our
mapping, then `web/static/src/scss/primary_variables.scss`. Every colour change rewrites the attachment, moves
both URLs to the new hash and clears the assets cache, so bundle versions change and browsers fetch new CSS.
This is the technique `website` uses for its customised SCSS.

## Fonts

| File | Source | SHA-256 |
|---|---|---|
| `noto-sans-latin-wght-normal.woff2` | `@fontsource-variable/noto-sans` 5.3.1 | `51ca196f49a33e79e7870ff88ebd2829a3f627a51e7d690986618f0e7ad2b52d` |
| `noto-sans-latin-ext-wght-normal.woff2` | `@fontsource-variable/noto-sans` 5.3.1 | `6d5a79315528df191b9d86f97b0c4272a8b588fcb166773fe6588ac795de0613` |
| `noto-sans-cyrillic-wght-normal.woff2` | `@fontsource-variable/noto-sans` 5.3.1 | `6ab64433de6077ca5ad31b05420450ce986a616a4ea47b6ad16f3217055dafc3` |
| `noto-sans-cyrillic-ext-wght-normal.woff2` | `@fontsource-variable/noto-sans` 5.3.1 | `82ff72b28e6610f2c62de49d0f295c160a157b2718fa814bb6c512ebfdebb31d` |
| `noto-sans-georgian-georgian-wght-normal.woff2` | `@fontsource-variable/noto-sans-georgian` 5.3.2 | `3fc0dec93921c7b8032a09d7ae93856c4bf6391c135dc80b61fd24c9ea1ab449` |
| `OFL-NotoSans.txt` | licence of `@fontsource-variable/noto-sans` | `54ec7b5a35310ad66f9f3091426f7028484cbf9ae1ab5da30122ee412a3009e1` |
| `OFL-NotoSansGeorgian.txt` | licence of `@fontsource-variable/noto-sans-georgian` | `ce5a578b196eda1214696ddd63fb65ec30c58d9ff1f5c2affaed550d2254a1ca` |

Packages: https://registry.npmjs.org/@fontsource-variable/noto-sans/-/noto-sans-5.3.1.tgz and
https://registry.npmjs.org/@fontsource-variable/noto-sans-georgian/-/noto-sans-georgian-5.3.2.tgz,
both SIL Open Font License 1.1. Variable weight 100 to 900. Coverage checked with fontTools: Russian 66/66,
Azerbaijani Latin 66/66, Georgian U+10D0 to U+10FA 43/43, Kazakh Cyrillic 18/18.

## Known limits

- Dark mode: `web.assets_web_dark` includes the backend bundle, so tokens apply, but the dark `*.dark.scss`
  files of Odoo and `web_responsive` come later and override many colours. Dark mode is not designed.
- Dark backgrounds: a dark background seed is supported by the contrast rules, but Odoo's own greys and
  shadows stay light-theme values, so some views look uneven.
- Icons are cropped to a square and scaled down, never up: an uploaded 64 px icon is served at 64 px for
  every size. Upload at least 512 px.
- Login page with `website` installed: `website` adds `website.login_layout` (priority 20), which replaces
  the whole `t-call="web.frontend_layout"` element of `web.login_layout` with `t-call="website.layout"`. Our
  login view (priority 16) is applied first and its changes (body class, shop name under the logo, removed
  "Powered by Odoo" link, card colours) are discarded by that replacement. The page then shows the website
  header and footer; the tokens still load through `web.assets_frontend`, and the footer promotion is empty
  because `web.brand_promotion_message` is blanked.
- Favicon with `website` installed: `website.layout` sets `x_icon` to
  `website.image_url(website, 'favicon')` (`website/views/website_templates.xml`), and `website.favicon`
  defaults to Odoo's `web/static/img/favicon.ico` (`website/models/website.py`). Since the login page also
  goes through `website.layout` (previous point), the login page and every storefront page show the Odoo
  favicon; only back-office pages use `/ohb_brand/icon/32`.
- What the storefront module (which may depend on `website`) has to do to finish both points: inherit
  `website.layout` and set `x_icon` to `'/ohb_brand/icon/32'` (attribute `t-value` of
  `//t[@t-set='x_icon']`), or keep `website.favicon` in sync with `ohb_brand_icon`; and restyle the login
  page inside `website.layout` (for example `website.login_layout`'s `oe_website_login_container`) using the
  `--ohb-*` properties, the shop name and the logo, and drop the Odoo links there.
- Scoped app shortcuts (`/scoped_app` and `/web/manifest.scoped_app_manifest` in
  `web/controllers/webmanifest.py`) still use Odoo's iOS icon and the `#714B67` theme and background
  colours, because both are hard-coded inside the route methods; changing them means re-implementing those
  routes. Their fallback icon does use our mark, through `_icon_path()`. The main web manifest is branded.

## Defaults that are easy to change

| Decision | Default | How to change |
|---|---|---|
| What "Reset to default" returns to | The neutral shipped palette (`ohb_brand.palette_neutral`); the brand stays marked as customised | Change `res.company._ohb_brand_reset_palette()` in `models/res_company.py` to `return self.ohb_brand_starting_palette_id or self.env.ref("ohb_brand.palette_neutral")` to return to the niche starting palette. Settings and `ohb_brand_reset()` both go through this method. Then update `TestBrandPalette.test_reset_returns_to_neutral_and_stays_customized` in `tests/test_palette.py`, which asserts the neutral result after a niche starting palette (expect the niche palette instead). |
| Navbar style | Primary colour with `on-primary` text | Set `$ohb-navbar-light: true !default;` in `static/src/scss/palette.scss` for a white navbar (card background, ink text, secondary hover, active-bg active). Both styles keep 4.5:1 text contrast. `TestBrandAssets.test_compiled_white_navbar_option` compiles this option. |
