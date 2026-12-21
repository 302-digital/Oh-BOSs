import re

import pytz
from odoo import Command, api, models
from odoo.exceptions import AccessError, UserError
from odoo.modules.module import Manifest

DESCRIPTOR_KEY = "ohb_country_pack"
DESCRIPTOR_FIELDS = ("country", "chart_template", "currency", "language", "timezone")
BASE_LANGUAGES = ("en_US", "ru_RU")
DEFAULT_TAX_FIELDS = ("account_sale_tax_id", "account_purchase_tax_id")
_COUNTRY_RE = re.compile(r"^[a-z]{2}$")


class OhbCountryPack(models.AbstractModel):
    _name = "ohb.country.pack"
    _description = "Oh BOSs country pack"

    @api.model
    def _pack_manifests(self):
        return {
            manifest.name: manifest.get(DESCRIPTOR_KEY)
            for manifest in Manifest.all_addon_manifests()
            if manifest.get("installable") and manifest.get(DESCRIPTOR_KEY) is not None
        }

    @api.model
    def _ensure_system_user(self):
        if not self.env.is_system():
            raise AccessError(self.env._("Only administrators can manage country packs."))

    @api.model
    def _resolve_company(self, company):
        if company is None or company is False:
            return self.env.company
        if isinstance(company, list | tuple) and len(company) == 1:
            company = company[0]
        if isinstance(company, models.BaseModel) and company._name == "res.company":
            if len(company) != 1:
                raise UserError(self.env._("Expected exactly one company."))
            company = company.id
        if not isinstance(company, int) or isinstance(company, bool):
            raise UserError(
                self.env._("Expected a company id or record, got %(value)r.", value=company)
            )
        record = self.env["res.company"].browse(company)
        if not record.sudo().exists():
            raise UserError(self.env._("Company %(id)s does not exist.", id=record.id))
        if record not in self.env.companies:
            raise AccessError(
                self.env._("Company %(id)s is not among your allowed companies.", id=record.id)
            )
        return record

    @api.model
    def _check_descriptor(self, module, descriptor):
        def fail(reason):
            raise UserError(
                self.env._(
                    "Country pack %(module)s has an invalid %(key)s descriptor: %(reason)s",
                    module=module,
                    key=DESCRIPTOR_KEY,
                    reason=reason,
                )
            )

        if not isinstance(descriptor, dict):
            fail("it must be a dict")
        missing = [key for key in DESCRIPTOR_FIELDS if key not in descriptor]
        if missing:
            fail(f"missing keys {missing}")
        unknown = sorted(set(descriptor) - set(DESCRIPTOR_FIELDS))
        if unknown:
            fail(f"unknown keys {unknown}")
        not_text = [
            k for k in DESCRIPTOR_FIELDS if not isinstance(descriptor[k], str) or not descriptor[k]
        ]
        if not_text:
            fail(f"keys {not_text} must be non-empty strings")
        if not _COUNTRY_RE.match(descriptor["country"]):
            fail(f"country {descriptor['country']!r} is not a lower-case ISO 3166-1 alpha-2 code")
        if descriptor["timezone"] not in pytz.all_timezones_set:
            fail(f"timezone {descriptor['timezone']!r} is unknown")
        country = self.env.ref(f"base.{descriptor['country']}", raise_if_not_found=False)
        if not country or country._name != "res.country":
            fail(f"country {descriptor['country']!r} does not exist")
        currency = (
            self.env["res.currency"]
            .with_context(active_test=False)
            .search([("name", "=", descriptor["currency"])], limit=1)
        )
        if not currency:
            fail(f"currency {descriptor['currency']!r} does not exist")
        language = (
            self.env["res.lang"]
            .with_context(active_test=False)
            .search([("code", "=", descriptor["language"])], limit=1)
        )
        if not language:
            fail(f"language {descriptor['language']!r} does not exist")
        return country, currency

    @api.model
    def _installed_modules(self, names):
        modules = (
            self.env["ir.module.module"]
            .sudo()
            .search([("name", "in", list(names)), ("state", "=", "installed")])
        )
        return set(modules.mapped("name"))

    @api.model
    def available(self):
        self._ensure_system_user()
        packs = self._pack_manifests()
        installed = self._installed_modules(packs)
        result = []
        for module, descriptor in packs.items():
            country, currency = self._check_descriptor(module, descriptor)
            result.append(
                {
                    "module": module,
                    "country_code": descriptor["country"],
                    "country_id": country.id,
                    "country_name": country.name,
                    "currency": currency.name,
                    "language": descriptor["language"],
                    "timezone": descriptor["timezone"],
                    "phone_code": country.phone_code,
                    "installed": module in installed,
                }
            )
        return sorted(result, key=lambda pack: (pack["country_name"], pack["module"]))

    @api.model
    def _find_pack(self, country_code):
        code = country_code.lower()
        matches = [
            (module, descriptor)
            for module, descriptor in self._pack_manifests().items()
            if isinstance(descriptor, dict) and descriptor.get("country") == code
        ]
        if not matches:
            raise UserError(self.env._("No country pack found for %(code)s.", code=country_code))
        if len(matches) > 1:
            raise UserError(
                self.env._(
                    "Several country packs declare %(code)s: %(modules)s",
                    code=country_code,
                    modules=", ".join(sorted(module for module, _d in matches)),
                )
            )
        return matches[0]

    @api.model
    def applied(self, company=None):
        self._ensure_system_user()
        company = self._resolve_company(company)
        packs = self._pack_manifests()
        installed = self._installed_modules(packs)
        for module, descriptor in packs.items():
            if (
                module in installed
                and isinstance(descriptor, dict)
                and company.country_id.code == str(descriptor.get("country", "")).upper()
                and company.chart_template == descriptor.get("chart_template")
            ):
                return descriptor["country"]
        return False

    @api.model
    def apply(self, country_code, company=None):
        self._ensure_system_user()
        if not isinstance(country_code, str):
            raise UserError(
                self.env._("Expected a country code string, got %(value)r.", value=country_code)
            )
        company = self._resolve_company(company)
        module, descriptor = self._find_pack(country_code)
        country, currency = self._check_descriptor(module, descriptor)
        if module not in self._installed_modules([module]):
            raise UserError(self.env._("Country pack %(module)s is not installed.", module=module))
        chart_loaded = self._apply_chart(company, descriptor, country)
        self._apply_currency(company, currency)
        self._apply_tax_defaults(company, descriptor, chart_loaded)
        self._apply_timezone(company, descriptor["timezone"])
        self._apply_languages(descriptor)
        return True

    @api.model
    def _apply_chart(self, company, descriptor, country):
        template_code = descriptor["chart_template"]
        if company.country_id == country and company.chart_template == template_code:
            return False
        if template_code not in self.env["account.chart.template"]._get_chart_template_mapping():
            raise UserError(
                self.env._("Chart of accounts %(code)s is not available.", code=template_code)
            )
        if company._existing_accounting():
            raise UserError(
                self.env._(
                    "Company %(company)s already has journal items under another country or "
                    "chart of accounts, so country pack %(code)s cannot be applied.",
                    company=company.display_name,
                    code=descriptor["country"],
                )
            )
        if company.country_id != country:
            company.country_id = country
        self.env["account.chart.template"].try_loading(template_code, company, install_demo=False)
        return True

    @api.model
    def _apply_currency(self, company, currency):
        if not currency.active:
            currency.active = True
        if company.currency_id != currency:
            company.currency_id = currency

    @api.model
    def _apply_tax_defaults(self, company, descriptor, chart_loaded):
        self._clear_default_taxes(company, chart_loaded)
        if chart_loaded:
            env = self.env
            company_id = company.id

            # A company created with a country in this transaction gets a chart reload queued
            # by account for commit time, and that reload refills empty default taxes.
            @env.cr.precommit.add
            def clear_after_deferred_chart_reload():
                target = env["res.company"].browse(company_id).exists()
                if target:
                    env["ohb.country.pack"]._clear_default_taxes(target, True)

    @api.model
    def _clear_default_taxes(self, company, include_records):
        set_fields = {fname: False for fname in DEFAULT_TAX_FIELDS if company[fname]}
        if set_fields:
            company.write(set_fields)
        if not include_records:
            return
        taxes = (
            self.env["account.tax"]
            .sudo()
            .with_context(active_test=False)
            .search([("company_id", "=", company.id)])
        )
        if not taxes:
            return
        products = (
            self.env["product.template"]
            .sudo()
            .with_context(active_test=False)
            .search(["|", ("taxes_id", "in", taxes.ids), ("supplier_taxes_id", "in", taxes.ids)])
        )
        for product in products:
            product.write(
                {
                    "taxes_id": [Command.unlink(t.id) for t in product.taxes_id & taxes],
                    "supplier_taxes_id": [
                        Command.unlink(t.id) for t in product.supplier_taxes_id & taxes
                    ],
                }
            )
        accounts = (
            self.env["account.account"]
            .sudo()
            .with_context(active_test=False)
            .search([("tax_ids", "in", taxes.ids)])
        )
        for account in accounts:
            account.write({"tax_ids": [Command.unlink(t.id) for t in account.tax_ids & taxes]})

    @api.model
    def _apply_timezone(self, company, timezone):
        if company.partner_id.tz != timezone:
            company.partner_id.tz = timezone
        users = self.env["res.users"].search(
            [("share", "=", False), ("company_id", "=", company.id), ("tz", "=", False)]
        )
        if users:
            users.write({"tz": timezone})
        defaults = self.env["ir.default"].sudo()
        for model_name in ("res.partner", "res.users"):
            if defaults._get(model_name, "tz", company_id=company.id) != timezone:
                defaults.set(model_name, "tz", timezone, company_id=company.id)

    @api.model
    def _apply_languages(self, descriptor):
        languages = self.env["res.lang"]
        for code in (*BASE_LANGUAGES, descriptor["language"]):
            if not languages._activate_and_install_lang(code):
                raise UserError(self.env._("Language %(code)s does not exist.", code=code))
