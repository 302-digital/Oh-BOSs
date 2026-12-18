import re
from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz
from babel import Locale, UnknownLocaleError
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import LazyTranslate

_lt = LazyTranslate(__name__)

RESULT_VERSION = 1
PERIOD_DAYS = {"today": 1, "7d": 7, "30d": 30}
CART_STATES = ["draft", "sent"]
TOP_PRODUCTS_LIMIT = 8
STOCK_ROWS_LIMIT = 100
FUNNEL_KEYS = ("dialogs", "leads", "carts", "orders")
ORDER_COUNT = _lt("one {# order} other {# orders}")
PLURAL_FORM = re.compile(r"(\w+)\s*\{([^{}]*)\}")


class OhbSalesScreen(models.AbstractModel):
    _name = "ohb.sales.screen"
    _description = "Owner sales screen"

    @api.model
    def _access_group_xmlids(self):
        return ["sales_team.group_sale_manager"]

    @api.model
    def _shop_tz(self):
        return self.env.company.partner_id.tz or self.env.user.tz or "UTC"

    @api.model
    def _order_domain(self, company):
        return [("state", "=", "sale")]

    @api.model
    def _low_stock_limit(self):
        return 3.0

    @api.model
    def _funnel_lead_domain(self, company):
        return None

    @api.model
    def _funnel_dialog_count(self, company, start, end, leads):
        return len(leads)

    @api.model
    def get_figures(self, period="30d"):
        user = self.env.user
        if not any(user.has_group(xmlid) for xmlid in self._access_group_xmlids()):
            raise AccessError(self.env._("You are not allowed to open the sales screen."))
        if period not in PERIOD_DAYS:
            raise UserError(self.env._("Unknown period: %s", period))
        company = self.env.company
        return self.with_context(allowed_company_ids=company.ids)._figures(company, period)

    @api.model
    def _figures(self, company, period):
        currency = company.currency_id
        tz_name = self._shop_tz()
        tz = pytz.timezone(tz_name)
        today = pytz.utc.localize(fields.Datetime.now()).astimezone(tz).date()

        def day_start(day):
            local = tz.localize(datetime.combine(day, time.min))
            return local.astimezone(pytz.utc).replace(tzinfo=None)

        end = day_start(today + timedelta(days=1))
        starts = {
            key: day_start(today - timedelta(days=days - 1)) for key, days in PERIOD_DAYS.items()
        }
        start = starts[period]
        end_s = fields.Datetime.to_string(end)

        company_domain = [("company_id", "=", company.id)]
        sold_domain = company_domain + list(self._order_domain(company))
        orders_domain = sold_domain + [
            ("date_order", ">=", fields.Datetime.to_string(start)),
            ("date_order", "<", end_s),
        ]

        Order = self.env["sale.order"]
        window = Order.search_fetch(
            sold_domain
            + [
                ("date_order", ">=", fields.Datetime.to_string(min(starts.values()))),
                ("date_order", "<", end_s),
            ],
            [
                "date_order",
                "amount_total",
                "currency_id",
                "currency_rate",
                "source_id",
                "opportunity_id",
            ],
        )
        amounts = {order.id: self._company_amount(order, currency) for order in window}

        revenue = {}
        for key, bucket_start in starts.items():
            bucket = window.filtered(lambda o, s=bucket_start: o.date_order >= s)
            revenue[key] = {
                "amount": currency.round(sum(amounts[o.id] for o in bucket)),
                "order_count": len(bucket),
                "order_count_label": self._plural_text(len(bucket), ORDER_COUNT),
            }
        orders = window.filtered(lambda o: o.date_order >= start)
        orders_amount = currency.round(sum(amounts[o.id] for o in orders))

        carts_domain = (
            company_domain
            + [("state", "in", CART_STATES), ("order_line", "!=", False)]
            + [("partner_id", "not in", self._public_partner_ids())]
        )
        carts = Order.search_fetch(carts_domain, ["amount_total", "currency_id", "currency_rate"])

        return {
            "version": RESULT_VERSION,
            "company": {"id": company.id, "name": company.name},
            "currency": {
                "id": currency.id,
                "name": currency.name,
                "symbol": currency.symbol,
                "position": currency.position,
                "decimal_places": currency.decimal_places,
            },
            "timezone": tz_name,
            "period": {
                "key": period,
                "days": PERIOD_DAYS[period],
                "date_from": fields.Date.to_string(today - timedelta(days=PERIOD_DAYS[period] - 1)),
                "date_to": fields.Date.to_string(today),
            },
            "revenue": revenue,
            "orders": {
                "count": len(orders),
                "revenue": orders_amount,
                "average": currency.round(orders_amount / len(orders)) if orders else 0.0,
                "domain": orders_domain,
            },
            "carts": {
                "count": len(carts),
                "amount": currency.round(sum(self._company_amount(o, currency) for o in carts)),
                "domain": carts_domain,
            },
            "top_products": self._top_products(orders, amounts, orders_domain, currency),
            "sources": self._sources(orders, amounts, orders_domain, currency),
            "funnel": self._funnel(company, start, end, sold_domain),
            "stock": self._stock(company),
        }

    @api.model
    def _plural_category(self, count, lang=None):
        try:
            return Locale.parse(lang or self.env.lang or "en_US").plural_form(count)
        except (TypeError, ValueError, UnknownLocaleError):
            return "other"

    @api.model
    def _plural_text(self, count, term):
        source = self.with_context(lang="en_US").env._(term)
        patterns = [(source, "en_US")]
        translated = self.env._(term)
        if translated != source:
            patterns.insert(0, (translated, self.env.lang))
        for pattern, lang in patterns:
            forms = {key: text.strip() for key, text in PLURAL_FORM.findall(pattern)}
            text = forms.get(self._plural_category(count, lang)) or forms.get("other")
            if text:
                return text.replace("#", str(count))
        return str(count)

    @api.model
    def _company_amount(self, order, currency):
        if order.currency_id == currency or not order.currency_rate:
            return order.amount_total
        return order.amount_total / order.currency_rate

    @api.model
    def _public_partner_ids(self):
        users = (
            self.env["res.users"]
            .with_context(active_test=False)
            .search([("share", "=", True), ("active", "=", False)])
        )
        return users.filtered(lambda u: u.has_group("base.group_public")).partner_id.ids

    @api.model
    def _top_products(self, orders, amounts, orders_domain, currency):
        if not orders:
            return []
        rates = {o.id: amounts[o.id] / o.amount_total if o.amount_total else 1.0 for o in orders}
        groups = self.env["sale.order.line"]._read_group(
            [
                ("order_id", "in", orders.ids),
                ("display_type", "=", False),
                ("is_downpayment", "=", False),
                ("product_id", "!=", False),
            ],
            ["order_id", "product_id", "product_uom_id"],
            ["product_uom_qty:sum", "price_total:sum"],
        )
        totals = defaultdict(lambda: [0.0, 0.0])
        for order, product, uom, qty, price_total in groups:
            row = totals[product]
            row[0] += uom._compute_quantity(qty, product.uom_id) if uom else qty
            row[1] += price_total * rates[order.id]
        ranked = sorted(
            totals.items(), key=lambda item: (-item[1][1], -item[1][0], item[0].display_name)
        )
        return [
            {
                "product_id": product.id,
                "name": product.display_name,
                "qty": qty,
                "uom": product.uom_id.name,
                "revenue": currency.round(amount),
                "domain": orders_domain + [("order_line.product_id", "=", product.id)],
            }
            for product, (qty, amount) in ranked[:TOP_PRODUCTS_LIMIT]
        ]

    @api.model
    def _sources(self, orders, amounts, orders_domain, currency):
        totals = defaultdict(lambda: [0, 0.0])
        for order in orders:
            row = totals[order.source_id or order.opportunity_id.source_id]
            row[0] += 1
            row[1] += amounts[order.id]
        rows = []
        for source, (count, amount) in totals.items():
            if source:
                domain = orders_domain + [
                    "|",
                    ("source_id", "=", source.id),
                    "&",
                    ("source_id", "=", False),
                    ("opportunity_id.source_id", "=", source.id),
                ]
            else:
                domain = orders_domain + [
                    ("source_id", "=", False),
                    "|",
                    ("opportunity_id", "=", False),
                    ("opportunity_id.source_id", "=", False),
                ]
            rows.append(
                {
                    "source_id": source.id,
                    "name": source.name if source else self.env._("No source"),
                    "count": count,
                    "revenue": currency.round(amount),
                    "domain": domain,
                }
            )
        rows.sort(key=lambda r: (-r["count"], -r["revenue"], r["name"]))
        return rows

    @api.model
    def _funnel(self, company, start, end, sold_domain):
        lead_domain = self._funnel_lead_domain(company)
        if lead_domain is None:
            return {"available": False, "steps": []}
        leads_domain = [
            ("company_id", "=", company.id),
            ("active", "in", [True, False]),
            ("create_date", ">=", fields.Datetime.to_string(start)),
            ("create_date", "<", fields.Datetime.to_string(end)),
        ] + list(lead_domain)
        Lead = self.env["crm.lead"].with_context(active_test=False)
        leads = Lead.search(leads_domain)
        company_orders = [("company_id", "=", company.id)]
        carts_domain = leads_domain + [
            ("order_ids", "any", company_orders + [("state", "!=", "cancel")])
        ]
        won_domain = leads_domain + [("order_ids", "any", sold_domain)]
        dialogs = self._funnel_dialog_count(company, start, end, leads)
        counts = {
            "dialogs": (dialogs, leads_domain if dialogs == len(leads) else False),
            "leads": (len(leads), leads_domain),
            "carts": (Lead.search_count(carts_domain), carts_domain),
            "orders": (Lead.search_count(won_domain), won_domain),
        }
        return {
            "available": True,
            "steps": [
                {
                    "key": key,
                    "count": counts[key][0],
                    "percent": round(100.0 * counts[key][0] / dialogs, 1) if dialogs else 0.0,
                    "domain": counts[key][1],
                }
                for key in FUNNEL_KEYS
            ],
        }

    @api.model
    def _stock(self, company):
        limit = self._low_stock_limit()
        products = self.env["product.product"].search(
            [
                ("company_id", "in", [company.id, False]),
                ("sale_ok", "=", True),
                ("is_storable", "=", True),
            ]
        )
        rows = []
        out_count = low_count = 0
        for product in products:
            qty = product.qty_available
            if qty <= 0:
                level = "out"
                out_count += 1
            elif qty <= limit:
                level = "low"
                low_count += 1
            else:
                continue
            rows.append(
                {
                    "product_id": product.id,
                    "template_id": product.product_tmpl_id.id,
                    "name": product.display_name,
                    "qty": qty,
                    "uom": product.uom_id.name,
                    "level": level,
                }
            )
        rows.sort(key=lambda r: (r["qty"], r["name"], r["product_id"]))
        return {
            "low_limit": limit,
            "total": len(products),
            "out_count": out_count,
            "low_count": low_count,
            "rows": rows[:STOCK_ROWS_LIMIT],
        }
