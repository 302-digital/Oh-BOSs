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
7. Modules that gate on `sales_team.group_sale_manager` (menus, server-side checks) are Owner-only by
   construction: Owner implies that group, Manager does not. The optional module `ohb_sales_screen`
   is one such case: its menu and `get_figures` are Owner-only, pinned by `TestSalesScreenGate`, which runs
   only when that module is installed.
8. Applying a country pack (`env["ohb.country.pack"]`, module `ohb_country`) is Owner-only by construction:
   it checks `env.is_system()`, which Owner satisfies through `base.group_system`. Pinned by
   `TestCountryPackGate`, which runs only when that module is installed.

## Action table

"Enforced by": `ACL` = already enforced through the role's standard Odoo groups; `action layer` = stock Odoo
permits it in the UI, so the assistant's shared action catalog must check the role itself.
Rows marked (*) are a proposal that awaits a pending product decision.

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
| settings, users and roles | yes | yes | no | ACL |
| shop identity: company name, logo, address, tax id, bank accounts | yes | yes | no | ACL on `res.company` and `res.partner.bank`, plus the Python guard on `res.partner` (see below) |
| finance configuration (journals, taxes, chart of accounts) | yes | yes | no | ACL |
| finance documents | yes | yes | read invoices; generate a draft invoice from a sale order; no create, edit, post or delete of invoices | ACL, see below |

## Why a Manager can confirm a sale order

`sale.order` write is granted to `sales_team.group_sale_salesman`
(`addons/sale/security/ir.model.access.csv`: `access_sale_order,sale.order,model_sale_order,
sales_team.group_sale_salesman,1,1,1,0`). `action_confirm` calls `_action_confirm` which requires
write access on the order; it performs no extra `has_group` check as of Odoo 19.

**If upstream adds a group gate to `action_confirm`**: add `sales_team.group_sale_manager` to
Manager's `implied_ids` in `ohb_roles_security.xml`. The test `test_manager_can_confirm_sale_order`
will catch regressions on the next CI run after an upstream upgrade.

## Manager and finance documents

`sale.order._create_invoices` creates the invoice in sudo (`_create_account_invoices` in
`sale/models/sale_order.py`: "a salesperson must be able to generate an invoice from a sale order without
billing access rights. However, he should not be able to create an invoice from scratch"). The Manager's
`sales_team.group_sale_salesman` has read-only ACL on `account.move` and `account.move.line`
(`sale/security/ir.model.access.csv`), so a Manager can read invoices and generate a draft one from an order,
but cannot create, edit, post or delete invoices directly. `test_manager_invoice_access_is_read_only` pins
the ACL half. The generation itself is not exercised by a test because the test database is not guaranteed to
have a chart of accounts.

## Shop identity is protected by a small set of Python guards

`res.company.name`, `logo`, `vat`, `email`, `phone`, `website`, `company_registry` and `bank_ids` are related
fields of the company's partner, and the address fields have inverses that write to it. Writing them on the
partner bypasses the ACL on `res.company`, and `sales_team.group_sale_salesman` can write `res.partner`.
Stock Odoo guards only partners that have users, and attachment access follows write access on the linked
record only.

The module therefore has two Python files under `models/`. Unless the environment is superuser or the user
holds `base.group_erp_manager` (Owner does through `base.group_system`), the guards cover exactly this:

1. `res.partner.write` raises `AccessError` when a record is the partner of a `res.company` and the values
   touch an identity field. The set is computed from the model and cached: every `res.company` field related
   to `partner_id.<field>`, the company address fields, the image size variants of `image_1920`, plus
   `active`, `parent_id`, `is_company` and `company_id`.
2. `res.partner._handle_first_contact_creation` (used by contact import) does nothing when the parent is a
   company partner, so creating or importing the first contact under the company cannot copy its address
   onto the company. Adding the contact itself still works.
3. `ir.attachment` `create` (checked on the created records, so context defaults such as `default_res_id`
   are covered), `write` and `unlink` raise `AccessError` for attachments of an identity field
   (the logo and its size variants) of a company partner, including re-pointing an existing attachment onto
   one. Ordinary attachments of the company partner, such as chatter files, are not affected. Attachments of
   `res.company` fields are already refused because Manager has no write access on `res.company`.

Other fields of the company partner (notes, ordinary sales and messaging) and all other partners stay
writable. Bank accounts of the company partner and deleting the partner are already denied by ACL for Manager
(`res.partner.bank` is read-only and `res.partner` has no unlink for him). A side effect: editing a child
contact of the company partner so that its address syncs upward to the company partner is denied too:
`_fields_sync` writes a `contact`-type child's address to its parent whenever the child's address fields
changed and differ from the parent's. So a Manager who edits such a child's address, or creates one while the
company has no address, gets the "only an administrator" error; when the company has an address, a newly
created `contact`-type child simply takes the company's address. Use another address type (delivery, invoice,
other) for the contact, or ask the Owner.

Not guaranteed: optional modules that add other company-identity storage (their own models or fields not
related to the company partner) are outside these guards and need their own protection.

## Owner has `base.group_system`

`base.group_system` is Odoo's superuser group for the UI layer. It gives access to the Settings and
Apps menus, and implies `base.group_erp_manager` (write on `res.users`, `res.groups`, `res.company`).
An Owner can therefore manage users, assign roles to other users, and change company settings.
Any Odoo mechanism that checks `is_admin()` or `has_group("base.group_system")` applies to Owner.
Technical menus (Database Structure, Automation, etc.) are gated by `base.group_no_one`, which Owner
does not hold by default, so they are hidden until the Owner turns on developer mode. After that an Owner
sees the Technical menu, including server actions that run Python code. This follows from implying
`base.group_system`.

## Assigning a role to a user

Open the user form (`Settings > Users & Companies > Users`). The "Shop role" selector shows
Manager and Owner. Select one and save. Only one role per user is enforced by the privilege mechanism.
To check programmatically: `user.has_group("ohb_roles.group_ohb_manager")` returns True for both
Manager and Owner (Owner implies Manager); `user.has_group("ohb_roles.group_ohb_owner")` returns
True only for Owner.

## Roles and public sign-up

Installing Sales pulls in `portal` and `auth_signup`. Public sign-up is closed by the common-layer module
`ohb_signup_policy`, which is auto-installed with `auth_signup` and sets `auth_signup.invitation_scope` to
`b2b` on a fresh install (see `docs/deploy.md`). An Owner can reopen it in Settings. The roles neither depend
on that setting nor change it.

Whichever way it is set, a self-registered or invited user is created by copying the portal template user
(`base.template_portal_user_id`, `auth_signup/models/res_users.py`, `_create_user_from_template`), so it
holds only `base.group_portal`: neither Manager nor Owner, not even `base.group_user`. Portal ACL and record
rules limit it to its own sale orders and give it no write access on products. The scope is checked only in
`_signup_create_user`, not in `_create_user_from_template`. The tests `TestSelfRegisteredUserHasNoRole` call
`_create_user_from_template` (no mail, no HTTP, no dependence on the scope) and check group membership and
access.

## Defaults that are easy to change

Two owner decisions are pending. The current behaviour is the default. Each is one line in
`security/ohb_roles_security.xml` plus the matching test in `tests/test_roles.py`, class
`TestOwnerDecisionDefaults`.

| Decision | Default | Change |
|---|---|---|
| Owner implies `base.group_system` | yes: required for Settings, users and company; consequence: technical menus (in developer mode) and full admin | Remove the line `(4, ref('base.group_system')),` from `group_ohb_owner`. Tests to change: delete `TestOwnerDecisionDefaults.test_owner_implies_system_group`; in `TestOwnerAccess` delete or rework `test_settings_menu_visible_to_owner`, `test_owner_can_open_settings`, `test_owner_can_create_user_and_assign_manager`, `test_owner_can_write_company` and `test_owner_can_write_company_partner_identity`; `test_admin_is_owner` is unaffected. Side effect: Owner also loses the Brand settings page of `ohb_brand`, because its settings need `base.group_system`. |
| Owner implies `account.group_account_user` | no: invoices and journal/tax setup only | Add the line `(4, ref('account.group_account_user')),` to `group_ohb_owner`; replace `test_owner_does_not_imply_accountant_group` with an `assertIn`. Gives the full accounting views. |
