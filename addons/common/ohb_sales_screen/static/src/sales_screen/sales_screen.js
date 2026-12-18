import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { deserializeDate, formatDate } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { useService } from "@web/core/utils/hooks";
import { formatFloat } from "@web/core/utils/numbers";
import { Layout } from "@web/search/layout";

export class SalesScreen extends Component {
    static template = "ohb_sales_screen.SalesScreen";
    static components = { Layout };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.keepLast = new KeepLast();
        this.periods = [
            { key: "today", label: _t("Today") },
            { key: "7d", label: _t("7 days") },
            { key: "30d", label: _t("30 days") },
        ];
        this.funnelLabels = {
            dialogs: _t("Dialogs"),
            leads: _t("Leads"),
            carts: _t("Carts"),
            orders: _t("Orders"),
        };
        this.labels = { orders: _t("Orders"), carts: _t("Open carts") };
        this.display = { controlPanel: {} };
        this.state = useState({ period: "30d", data: null, error: null, loading: true });
        onWillStart(() => this.load());
    }

    async load(period = this.state.period) {
        this.state.period = period;
        this.state.loading = true;
        try {
            const data = await this.keepLast.add(
                this.orm.call("ohb.sales.screen", "get_figures", [period])
            );
            this.state.data = data;
            this.state.error = null;
        } catch (error) {
            this.state.error =
                error?.data?.message || error?.message || _t("The sales could not be loaded.");
        }
        this.state.loading = false;
    }

    get periodText() {
        const { date_from, date_to } = this.state.data.period;
        const from = formatDate(deserializeDate(date_from));
        const to = formatDate(deserializeDate(date_to));
        return from === to ? from : `${from} - ${to}`;
    }

    money(amount) {
        const currency = this.state.data.currency;
        const value = formatFloat(amount, { digits: [69, currency.decimal_places] });
        return currency.position === "after"
            ? `${value}\u00a0${currency.symbol}`
            : `${currency.symbol}\u00a0${value}`;
    }

    quantity(value) {
        return formatFloat(value, { digits: [69, 2], trailingZeros: false });
    }

    barWidth(percent) {
        return `width: ${Math.max(0, Math.min(100, percent))}%`;
    }

    openOrders(name, domain) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: "sale.order",
            domain,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            context: { create: false },
        });
    }

    openLeads(step) {
        if (!step.domain) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: this.funnelLabels[step.key],
            res_model: "crm.lead",
            domain: step.domain,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            context: { active_test: false, create: false },
        });
    }

    openProduct(row) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: row.name,
            res_model: "product.template",
            res_id: row.template_id,
            views: [[false, "form"]],
        });
    }
}

registry.category("actions").add("ohb_sales_screen", SalesScreen);
