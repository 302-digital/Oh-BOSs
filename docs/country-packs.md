# Country packs

A country pack configures a company for one country: country, chart of accounts, currency,
timezone and languages. It lives in the base layer and knows nothing about trade or niches.

| Module | Role | Depends |
|---|---|---|
| `ohb_country` | engine: discovers packs, applies one to a company | `account`, `phone_validation` |
| `ohb_country_az` | Azerbaijan pack | `ohb_country`, `l10n_aze` |

## Discovery contract

A pack is any installable module whose `__manifest__.py` has the key `ohb_country_pack`:

```python
"ohb_country_pack": {
    "country": "az",            # ISO 3166-1 alpha-2, lower case; must exist as base.<code>
    "chart_template": "az",     # account.chart.template code provided by a dependency
    "currency": "AZN",          # res.currency name
    "language": "az_AZ",        # res.lang code, activated next to en_US and ru_RU
    "timezone": "Asia/Baku",    # IANA timezone name
},
```

The manifest is the single source of truth and is readable before the module is installed.
All five keys are required, must be non-empty strings, and no other key is accepted. The engine
raises a `UserError` that names the module when a descriptor is invalid, when the country,
currency or language record does not exist, or when the timezone is unknown.

## API

Model `ohb.country.pack` (abstract). Every public method requires a system administrator
(`AccessError` otherwise). The model grants read access to `base.group_system` only, so generic
checks such as `check_access("read")` and `has_access("read")` agree with that rule.

```python
env["ohb.country.pack"].available()
# list of plain dicts sorted by country name, one per pack on the addons path, installed or not:
# {"module": "ohb_country_az", "country_code": "az", "country_id": <res.country id>,
#  "country_name": "Azerbaijan", "currency": "AZN", "language": "az_AZ",
#  "timezone": "Asia/Baku", "phone_code": 994, "installed": True}

env["ohb.country.pack"].apply("az", company=None)
# the pack module must be installed. Returns True.

env["ohb.country.pack"].applied(company=None)
# country code of the installed pack whose country and chart match the company, or False
```

`country_code` must be a string. `company` may be `None` or `False` (the current company,
`env.company`), a single `res.company` record, a company id, or a one-element list of an id.
Anything else, or an id that does not exist, raises `UserError`. The company must be among the
caller's allowed companies (`env.companies`, from `allowed_company_ids` in the context), else
`AccessError`.

All three methods are callable over RPC and return JSON-serialisable values. A wizard in the
web client calls them through the ORM service, for example
`orm.call("ohb.country.pack", "apply", ["az", companyId])`; the client sends the user's
allowed companies in the context. Server-side code that has just installed the pack module
calls `apply()` in a fresh environment after the registry reload.

`apply()` performs these steps in order:

1. Chart: if the company already has the pack's country and chart, nothing is loaded. Otherwise
   the company must have no journal items at all (draft or posted), else `UserError`; the
   country is set and the chart is loaded with `account.chart.template.try_loading`, which also
   sets the fiscal country and the currency of the fiscal country.
2. Currency: the pack currency is activated and set on the company if it differs.
3. Tax defaults (`_apply_tax_defaults`, see below).
4. Timezone: set on the company partner and on active internal users of the company that have
   none; company-scoped `ir.default` values for `tz` on `res.partner` and `res.users` give new
   partners and users of that company the pack timezone.
5. Languages: `en_US` stays active; `ru_RU` and the pack language are activated with
   `res.lang._activate_and_install_lang`, which loads their translations for every installed
   module. Modules installed later receive them through the normal Odoo mechanism.

A second call with the same country loads nothing and writes nothing that is already in place.
Installing a pack module does not reconfigure any company; the first-run wizard installs the
module, then calls `apply()` in a fresh environment.

## Taxes in v1

By owner decision, v1 applies no default taxes. After `apply()` the company has no default sale
or purchase tax, new products carry no customer or vendor tax, invoice lines carry no tax and
invoice totals have no tax amount. The taxes shipped by the chart are created, stay active and
can be selected by hand; they are only not defaults.

Default taxes reach a document from three places, and `_apply_tax_defaults` clears all three
for the company's own taxes right after the chart is loaded:

- the company's default sale and purchase tax, which `account` fills when it loads a chart;
- product taxes, onto which `account` copies those defaults for existing products;
- account default taxes (`account.account.tax_ids`): an invoice line whose product has no tax
  of the company takes the taxes of its income or expense account. `l10n_aze` sets VAT 18% on
  its income accounts (601-603) and on its cost and expense accounts (701-731).

A product without a company also receives the default taxes of every other company in the
database when it is created; those taxes never apply to documents of this company.

A company created with a country in the same transaction also gets a chart reload queued by
`account` for commit time. `apply()` registers its own clean-up after it, so the reload cannot
bring any of the three back. `tools/country_pack_tests.sh` checks this on a committed database
outside test mode.

A later tax-regime choice plugs into `_apply_tax_defaults`. A VAT regime would set the chart's
VAT 18% sale and purchase taxes as company defaults and keep the account default taxes instead of
clearing them. A simplified regime keeps the v1 behaviour: `l10n_aze` has no invoice-level tax
for the 2% simplified tax (it is a turnover tax), only a fiscal position for purchases from
simplified-tax suppliers.

## Adding a country

1. Find the chart of accounts: an Odoo core `l10n_*` module, or a third-party module vendored in
   `image/vendor.toml` with its directory added to `image/Dockerfile` and `image/odoo.conf` and a
   row in `docs/licensing.md`. Note its chart template code.
2. Check that the language exists in `res.lang` (`odoo/addons/base/data/res.lang.csv`). If it
   does not, the pack must create the record itself, inactive, so `apply()` activates it.
3. Create `addons/base/ohb_country_<code>/` with an empty `__init__.py` and a manifest that
   depends on `ohb_country` and the chart module and carries the `ohb_country_pack` descriptor.
4. Add `tests/` with a post-install `TransactionCase` that applies the pack to a new company
   and checks the result; `addons/base/ohb_country_az/tests/test_apply.py` is the model.
5. Add a section to this document with sources for every figure.

Nothing else changes: `available()` finds the pack, and `tools/run_tests.sh` picks up every
`addons/base/ohb_country_*` module on its own clean databases.

## Tests

`tools/run_tests.sh` sources `tools/country_pack_tests.sh`, which for every
`addons/base/ohb_country_*` module:

1. installs only that module on a fresh database with `--test-tags /<module>,/ohb_country` and
   fails if no test of either module started or if any module from `addons/common` or
   `addons/niche` got installed;
2. installs the module on a second fresh database without test mode, runs `apply(<code>)` through
   `odoo shell` on the main company and on a company created with the country in the same
   transaction, commits, and then checks with `psql` that every company has the pack currency
   and chart, no default sale or purchase tax at least one active tax and no account with a default
   tax, and that the three languages are active. After the commit it posts a customer invoice
   for a new product in every company and fails if a line has a tax or the invoice has a tax
   amount.

The pack modules are also installed and tested together with all other own modules in the
combined run.

## Azerbaijan (`ohb_country_az`)

| Item | Value |
|---|---|
| Chart of accounts | `l10n_aze`, template `az`, from [302-digital/odoo-l10n-az](https://github.com/302-digital/odoo-l10n-az) branch `19.0`, LGPL-3, pinned in `image/vendor.toml`. Odoo core has no Azerbaijan chart. |
| What the chart claims | Unified chart of accounts for commercial organisations of the Ministry of Finance (order I-38 of 2006-04-18, edition of Collegium decision Q-01 of 2017-01-30); 3 official digits plus 2 sub-account digits; VAT return rows defined by the module's authors, to be checked against the current official form. Not verified against the official text by this project. |
| Currency | AZN |
| Timezone | Asia/Baku |
| Phone code | +994 (from `res.country`); numbers are formatted by `phone_validation` |
| Languages | en_US, ru_RU, az_AZ |

Taxes shipped by `l10n_aze`, all present and active after `apply()`, none set as default in v1:

| Tax | Rate | Use |
|---|---|---|
| `az_vat_sale_18` | 18% | sale |
| `az_vat_sale_0` | 0% | sale, exports (mapped by the non-resident fiscal position) |
| `az_vat_sale_exempt` | 0% | sale, VAT-exempt |
| `az_vat_purchase_18` | 18% | purchase |
| `az_vat_purchase_exempt` | 0% | purchase without VAT (simplified-tax and individual suppliers) |
| `az_vat_purchase_rc_18` | 18% | purchase, reverse charge on non-resident services |
| `az_wht_nonresident_10` | -10% | purchase, withholding on payments to non-residents |
| `az_wht_dividend_10` | -10% | purchase, withholding on dividends |
| `az_wht_interest_10` | -10% | purchase, withholding on interest |
| `az_wht_rent_14` | -14% | purchase, withholding on rent paid to individuals |

Source for the VAT rate of 18%: PwC Worldwide Tax Summaries, Azerbaijan, Other taxes,
<https://taxsummaries.pwc.com/azerbaijan/corporate/other-taxes>. The same page gives the VAT
registration threshold of AZN 200,000. This is a secondary source: the official Tax Code
(article 173.1) could not be fetched, and the effective dates of these rates are not verified.
The withholding rates are as shipped by `l10n_aze` and were not checked by this project.

Not modelled by the pack: simplified tax of 2% of gross revenue for non-VAT payers up to
AZN 200,000 per 12 months and profit tax of 20% (PwC,
<https://taxsummaries.pwc.com/azerbaijan/corporate/taxes-on-corporate-income>; effective dates
not verified).

## Researched, not shipped

Georgia and Kazakhstan were researched for v1 and left out by owner decision.

- Georgia: Odoo core ships `l10n_ge` (template `ge`, default taxes VAT 18%); the language
  `ka_GE` exists in core. VAT 18% per PwC (<https://taxsummaries.pwc.com/georgia/corporate/other-taxes>).
  No source was found for a national standard chart of accounts.
- Kazakhstan: Odoo core ships `l10n_kz` with VAT taxes of 0%, 12% and 20% only, while the
  standard rate is 16% since 2026-01-01 under the new Tax Code according to secondary sources
  (PwC, <https://taxsummaries.pwc.com/kazakhstan/corporate/other-taxes>; Baker McKenzie,
  <https://www.bakermckenzie.com/en/insights/kazakhstan-new-tax-code>). The origin of the 20%
  taxes in core is not explained. Odoo core has no Kazakh language record, so a pack would have
  to create it, and only a few core modules carry Kazakh translations.
