import { Component } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { ActionDialog } from "@web/webclient/actions/action_dialog";

const brand = session.ohb_brand || {};
const brandName = brand.name || "Oh BOSs";

registry.category("services").add("ohb_brand_title", {
    dependencies: ["title"],
    start(env, { title }) {
        title.setParts({ ohb_brand: brandName });
    },
});

Dialog.defaultProps = { ...Dialog.defaultProps, title: brandName };
ActionDialog.defaultProps = { ...ActionDialog.defaultProps, title: brandName };

const userMenu = registry.category("user_menuitems");
for (const id of ["support", "odoo_account"]) {
    if (userMenu.contains(id)) {
        userMenu.remove(id);
    }
}

export class OhbNavbarLogo extends Component {
    static template = "ohb_brand.NavbarLogo";
    static props = {};

    setup() {
        this.logo = brand.navbar_logo;
        this.name = brandName;
    }
}

if (brand.navbar_logo) {
    registry.category("systray").add("ohb_brand.navbar_logo", { Component: OhbNavbarLogo }, { sequence: 2 });
}
