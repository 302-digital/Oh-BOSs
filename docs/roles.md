# Roles

Module: `ohb_roles` (common layer). Depends on `sale`, `crm`, `stock`, `account`, `website`.

## Two roles

Both sit under the privilege `ohb_roles.privilege_ohb_shop_role` ("Shop role"). The user form shows a single
selector; picking Owner automatically implies everything Manager implies.

### Manager (`ohb_roles.group_ohb_manager`)

Direct `implied_ids` (sources in Odoo 19 source tree inside the image):

| Group XML-ID | What it grants | Source file |
|---|---|---|
| `base.group_user` | Home menu, internal user baseline | `base/security/base_groups.xml` |
| `sales_team.group_sale_salesman_all_leads` | All sales orders and leads, CRM (implies `group_sale_salesman`) | `sales_team/security/sales_team_security.xml` |
| `stock.group_stock_user` | Inventory operations, stock quant write | `stock/security/stock_security.xml` |
| `product.group_product_manager` | Full CRUD on `product.template` and `product.product` | `product/security/product_security.xml` |

Manager does **not** have: `base.group_system`, `base.group_erp_manager`, any `account.group_account_*`,
`website.group_website_designer`.

### Owner (`ohb_roles.group_ohb_owner`)

Implies Manager (see above), plus:

| Group XML-ID | What it grants | Source file |
|---|---|---|
| `base.group_system` | Settings and Apps menus, `res.config.settings` write, implies `base.group_erp_manager` | `base/security/base_groups.xml` |
| `sales_team.group_sale_manager` | Sales configuration, all sales records | `sales_team/security/sales_team_security.xml` |
| `stock.group_stock_manager` | Inventory configuration | `stock/security/stock_security.xml` |
| `account.group_account_manager` | Full accounting, journal/tax/account write | `account/security/account_security.xml` |
| `website.group_website_designer` | Website editing and design | `website/security/website_security.xml` |

`base.group_system` transitively implies `base.group_erp_manager` (write on `res.users`, `res.groups`,
`res.company`) and `base.group_sanitize_override`. It also makes the Settings and Apps menus visible.
Any code that checks `has_group("base.group_system")` will pass for Owner.

## Wiring rule for other common-layer modules

A module in the common layer that adds features follows these steps:

1. Add `ohb_roles` to its `depends`.
2. Keep ACL (`ir.model.access.csv`) and record rules on **your own groups** (or standard Odoo groups),
   never on the role groups.
3. In your own security XML, wire your group into the role via additive `(4, ...)`:

```xml
<record id="ohb_roles.group_ohb_manager" model="res.groups">
    <field name="implied_ids" eval="[(4, ref('ohb_bot.group_ohb_bot_operator'))]"/>
</record>
<record id="ohb_roles.group_ohb_owner" model="res.groups">
    <field name="implied_ids" eval="[(4, ref('ohb_bot.group_ohb_bot_admin'))]"/>
</record>
```

4. Day-to-day work (orders, catalog, stock, leads, dialogs) goes to Manager; Owner inherits it.
   Configuration, credentials, tokens, anything under Settings, finance rules go to Owner only.
5. Never make your group imply a role group (direction is role -> feature group only).
6. For "owner only" menus or buttons: `groups="ohb_roles.group_ohb_owner"` on the element is acceptable.

## Action table

"Enforced by": `ACL` = already enforced through the role's standard Odoo groups; `action layer` = stock Odoo
permits it in the UI, so the shared action catalog (OHB-25/OHB-15) must check the role itself.
Rows marked (*) follow the proposal in OHB-A-2 and await the owner's confirmation.

| Action | Changes data | Owner | Manager | Enforced by |
|---|---|---|---|---|
| `shop_attention` | no | yes | yes | ACL |
| `orders_list`, `order_get` | no | yes | yes | ACL |
| `products_search`, `product_get` | no | yes | yes | ACL |
| `stock_low` | no | yes | yes | ACL |
| `dialogs_list`, `dialog_get` | no | yes | yes | ACL (bot module's group) |
| `sales_summary` | no | yes | no (*) | action layer |
| `product_create`, `product_update` | yes | yes | yes | ACL |
| `stock_set` | yes | yes | yes | ACL |
| `dialog_reply`, `dialog_handoff` | yes | yes | yes | ACL (bot module's group) |
| `order_confirm` | yes | yes | yes | ACL |
| `product_set_price` | yes | yes | no (*) | action layer |
| `product_set_published` | yes | yes | no (*) | action layer |
| `order_mark_paid` | yes | yes | no (*) | action layer |
| connect/disconnect an assistant | yes | yes | no | ACL (owner-only: `base.group_system`) |
| settings, users and roles, branding | yes | yes | no | ACL |
| finance configuration (journals, taxes, chart of accounts) | yes | yes | no | ACL |
| finance documents (invoices of orders) | yes | yes | only invoices raised from orders | ACL |

## Why a Manager can confirm a sale order

`sale.order` write is granted to `sales_team.group_sale_salesman`
(`addons/sale/security/ir.model.access.csv`: `access_sale_order,sale.order,model_sale_order,
sales_team.group_sale_salesman,1,1,1,0`). `action_confirm` calls `_action_confirm` which requires
write access on the order; it performs no extra `has_group` check as of Odoo 19.

**If upstream adds a group gate to `action_confirm`**: add `sales_team.group_sale_manager` to
Manager's `implied_ids` in `ohb_roles_security.xml`. The test `test_manager_can_confirm_sale_order`
will catch regressions on the next CI run after an upstream upgrade.

## Owner has `base.group_system`

`base.group_system` is Odoo's superuser group for the UI layer. It gives access to the Settings and
Apps menus, and implies `base.group_erp_manager` (write on `res.users`, `res.groups`, `res.company`).
An Owner can therefore manage users, assign roles to other users, and change company settings.
Any Odoo mechanism that checks `is_admin()` or `has_group("base.group_system")` applies to Owner.
Technical menus (Database Structure, Automation, etc.) are hidden by `base.group_no_one` and are
not affected.

## Assigning a role to a user

Open the user form (`Settings > Users & Companies > Users`). The "Shop role" selector shows
Manager and Owner. Select one and save. Only one role per user is enforced by the privilege mechanism.
To check programmatically: `user.has_group("ohb_roles.group_ohb_manager")` returns True for both
Manager and Owner (Owner implies Manager); `user.has_group("ohb_roles.group_ohb_owner")` returns
True only for Owner.
