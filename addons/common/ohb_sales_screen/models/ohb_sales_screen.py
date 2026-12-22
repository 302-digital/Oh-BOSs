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
CART_COUNT = _lt("one {# open cart} other {# open carts}")
UNCONVERTED_ORDERS = _lt(
    "one {# order without exchange rate} other {# orders without exchange rate}"
)
UNCONVERTED_CARTS = _lt("one {# cart without exchange rate} other {# carts without exchange rate}")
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
                "source_id",
                "opportunity_id",
            ],
        )
        carts_domain = (
            company_domain
            + [("state", "in", CART_STATES), ("order_line", "!=", False)]
            + [("partner_id", "not in", self._public_partner_ids())]
        )
        carts = Order.search_fetch(carts_domain, ["date_order", "amount_total", "currency_id"])
        rates = self._conversion_rates(window | carts, company)

        revenue = {}
        for key, bucket_start in starts.items():
            bucket = window.filtered(lambda o, s=bucket_start: o.date_order >= s)
            revenue[key] = {
                "amount": self._converted_total(bucket, rates, currency),
                "order_count": len(bucket),
                "order_count_label": self._plural_text(len(bucket), ORDER_COUNT),
                **self._unconverted_count(bucket, rates, UNCONVERTED_ORDERS),
            }
        orders = window.filtered(lambda o: o.date_order >= start)
        orders_amount = self._converted_total(orders, rates, currency)
        converted_count = sum(o.id in rates for o in orders)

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
                "average": (
                    currency.round(orders_amount / converted_count) if converted_count else 0.0
                ),
                "domain": orders_domain,
                **self._unconverted_count(orders, rates, UNCONVERTED_ORDERS),
            },
            "carts": {
                "count": len(carts),
                "amount": self._converted_total(carts, rates, currency),
                "domain": carts_domain,
                **self._unconverted_count(carts, rates, UNCONVERTED_CARTS),
            },
            "unconverted": self._unconverted(orders, carts, rates, currency),
            "top_products": self._top_products(orders, rates, orders_domain, currency),
            "sources": self._sources(orders, rates, orders_domain, currency),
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
    def _conversion_rates(self, orders, company):
        target = company.currency_id
        convertible = target
        foreign = orders.currency_id - target
        if foreign:
            groups = self.env["res.currency.rate"]._read_group(
                [
                    ("currency_id", "in", foreign.ids),
                    ("company_id", "in", (False, company.root_id.id)),
                    ("rate", ">", 0),
                ],
                ["currency_id"],
            )
            convertible = convertible.union(*(currency for (currency,) in groups))
        rates = {}
        by_rate = orders.grouped(lambda o: (o.currency_id, o.date_order.date()))
        for (currency, date), group in by_rate.items():
            if currency in convertible:
                rate = currency._convert(1.0, target, company, date, round=False)
                rates.update(dict.fromkeys(group.ids, rate))
        return rates

    @api.model
    def _converted_total(self, orders, rates, currency):
        return currency.round(sum(o.amount_total * rates.get(o.id, 0.0) for o in orders))

    @api.model
    def _unconverted_count(self, orders, rates, term):
        count = sum(o.id not in rates for o in orders)
        return {
            "unconverted_count": count,
            "unconverted_count_label": self._plural_text(count, term) if count else "",
        }

    @api.model
    def _unconverted(self, orders, carts, rates, currency):
        orders = orders.filtered(lambda o: o.id not in rates)
        carts = carts.filtered(lambda o: o.id not in rates)
        rows = []
        for foreign, group in (orders | carts).grouped("currency_id").items():
            order_count = len(group & orders)
            cart_count = len(group & carts)
            documents = [
                self._plural_text(count, term)
                for count, term in ((order_count, ORDER_COUNT), (cart_count, CART_COUNT))
                if count
            ]
            rows.append(
                {
                    "currency": foreign.name,
                    "order_count": order_count,
                    "cart_count": cart_count,
                    "amount": foreign.round(sum(group.mapped("amount_total"))),
                    "label": self.env._(
                        "Amounts do not include %(documents)s in %(currency)s: "
                        "no exchange rate to %(company_currency)s is set.",
                        documents=", ".join(documents),
                        currency=foreign.name,
                        company_currency=currency.name,
                    ),
                }
            )
        rows.sort(key=lambda r: r["currency"])
        return {"order_count": len(orders), "cart_count": len(carts), "currencies": rows}

    @api.model
    def _public_partner_ids(self):
        users = (
            self.env["res.users"]
            .with_context(active_test=False)
            .search([("share", "=", True), ("active", "=", False)])
        )
        return users.filtered(lambda u: u.has_group("base.group_public")).partner_id.ids

    @api.model
    def _top_products(self, orders, rates, orders_domain, currency):
        if not orders:
            return []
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
        product_orders = defaultdict(set)
        for order, product, uom, qty, price_total in groups:
            row = totals[product]
            row[0] += uom._compute_quantity(qty, product.uom_id) if uom else qty
            row[1] += price_total * rates.get(order.id, 0.0)
            product_orders[product].add(order.id)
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
                **self._unconverted_count(
                    orders.browse(product_orders[product]), rates, UNCONVERTED_ORDERS
                ),
            }
            for product, (qty, amount) in ranked[:TOP_PRODUCTS_LIMIT]
        ]

    @api.model
    def _sources(self, orders, rates, orders_domain, currency):
        by_source = orders.grouped(lambda o: o.source_id or o.opportunity_id.source_id)
        rows = []
        for source, group in by_source.items():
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
                    "count": len(group),
                    "revenue": self._converted_total(group, rates, currency),
                    "domain": domain,
                    **self._unconverted_count(group, rates, UNCONVERTED_ORDERS),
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
