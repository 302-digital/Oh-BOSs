from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


def _all_implied(group):
    seen = set()
    stack = list(group.implied_ids)
    while stack:
        g = stack.pop()
        if g.id in seen:
            continue
        seen.add(g.id)
        stack.extend(g.implied_ids)
    return group.env["res.groups"].browse(seen)


TINY_IMAGE = "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"


def _fixture(env, model, vals):
    record = env[model].sudo().search([], limit=1)
    return record or env[model].sudo().create(vals)


def _storable_product(env, name):
    return (
        env["product.product"].sudo().create({"name": name, "type": "consu", "is_storable": True})
    )


def _adjust_stock(env, user, product, location, first_qty, second_qty):
    quants = env["stock.quant"].with_user(user).with_context(inventory_mode=True)
    quant = quants.create(
        {
            "product_id": product.id,
            "location_id": location.id,
            "inventory_quantity_auto_apply": first_qty,
        }
    )
    stock = env["stock.quant"].with_user(user)
    after_create = stock._get_available_quantity(product, location)
    quant.with_user(user).write({"inventory_quantity_auto_apply": second_qty})
    return after_create, stock._get_available_quantity(product, location)


@tagged("post_install", "-at_install")
class TestRolesStructure(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager_group = cls.env.ref("ohb_roles.group_ohb_manager")
        cls.owner_group = cls.env.ref("ohb_roles.group_ohb_owner")

    def test_role_groups_have_no_acl(self):
        for group in (self.manager_group, self.owner_group):
            acls = self.env["ir.model.access"].search([("group_id", "=", group.id)])
            self.assertFalse(acls, f"Role group {group.name} must have no ACL entries")

    def test_role_groups_have_no_record_rules(self):
        for group in (self.manager_group, self.owner_group):
            rules = self.env["ir.rule"].search([("groups", "in", [group.id])])
            self.assertFalse(rules, f"Role group {group.name} must have no record rules")

    def test_manager_direct_implied_groups_present(self):
        expected_xml_ids = [
            "base.group_user",
            "sales_team.group_sale_salesman_all_leads",
            "stock.group_stock_user",
            "product.group_product_manager",
        ]
        for xml_id in expected_xml_ids:
            self.assertIn(
                self.env.ref(xml_id),
                self.manager_group.implied_ids,
                f"{xml_id} must be a direct implied group of Manager",
            )

    def test_manager_closure_excludes_privileged_groups(self):
        closure = _all_implied(self.manager_group)
        forbidden_xml_ids = [
            "base.group_system",
            "base.group_erp_manager",
            "account.group_account_manager",
            "account.group_account_user",
            "account.group_account_invoice",
            "website.group_website_designer",
        ]
        for xml_id in forbidden_xml_ids:
            grp = self.env.ref(xml_id, raise_if_not_found=False)
            if grp:
                self.assertNotIn(grp, closure, f"{xml_id} must not be in Manager closure")

    def test_owner_implies_manager(self):
        closure = _all_implied(self.owner_group)
        self.assertIn(self.manager_group, self.owner_group.implied_ids)
        self.assertIn(self.manager_group, closure)

    def test_sale_manager_group_is_owner_only(self):
        sale_manager = self.env.ref("sales_team.group_sale_manager")
        self.assertIn(sale_manager, _all_implied(self.owner_group))
        self.assertNotIn(sale_manager, _all_implied(self.manager_group))
        self.assertNotEqual(sale_manager, self.manager_group)

    def test_admin_is_owner(self):
        admin = self.env.ref("base.user_admin")
        self.assertTrue(
            admin.has_group("ohb_roles.group_ohb_owner"),
            "Built-in admin must have the Owner role after install",
        )


@tagged("post_install", "-at_install")
class TestOwnerDecisionDefaults(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.owner_closure = _all_implied(cls.env.ref("ohb_roles.group_ohb_owner"))

    def test_owner_implies_system_group(self):
        self.assertIn(self.env.ref("base.group_system"), self.owner_closure)

    def test_owner_does_not_imply_accountant_group(self):
        self.assertNotIn(self.env.ref("account.group_account_user"), self.owner_closure)


@tagged("post_install", "-at_install")
class TestSelfRegisteredUserHasNoRole(TransactionCase):
    def test_portal_template_user_holds_no_role(self):
        template = self.env.ref("base.template_portal_user_id")
        self.assertTrue(template.has_group("base.group_portal"))
        self.assertFalse(template.has_group("ohb_roles.group_ohb_manager"))
        self.assertFalse(template.has_group("ohb_roles.group_ohb_owner"))

    def test_user_created_from_portal_template_has_no_access(self):
        user = (
            self.env["res.users"]
            .sudo()
            ._create_user_from_template(
                {
                    "login": "ohb_self_registered",
                    "name": "OHB Self Registered",
                    "email": "ohb_self_registered@example.com",
                }
            )
        )
        self.assertTrue(user.has_group("base.group_portal"))
        self.assertFalse(user.has_group("base.group_user"))
        self.assertFalse(user.has_group("ohb_roles.group_ohb_manager"))
        self.assertFalse(user.has_group("ohb_roles.group_ohb_owner"))
        other = self.env["res.partner"].sudo().create({"name": "OHB Other Customer"})
        order = self.env["sale.order"].sudo().create({"partner_id": other.id})
        self.assertFalse(order.with_user(user).has_access("read"))
        product = self.env["product.template"].sudo().create({"name": "OHB Portal Product"})
        self.assertFalse(product.with_user(user).has_access("write"))


@tagged("post_install", "-at_install")
class TestManagerAccess(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        manager_group = cls.env.ref("ohb_roles.group_ohb_manager")
        cls.manager = cls.env["res.users"].create(
            {
                "name": "OHB Test Manager",
                "login": "ohb_test_manager",
                "email": "ohb_test_manager@example.com",
                "group_ids": [(6, 0, [manager_group.id])],
            }
        )
        owner_group = cls.env.ref("ohb_roles.group_ohb_owner")
        cls.owner = cls.env["res.users"].create(
            {
                "name": "OHB Test Owner",
                "login": "ohb_test_owner",
                "email": "ohb_test_owner@example.com",
                "group_ids": [(6, 0, [owner_group.id])],
            }
        )

    def test_manager_cannot_create_config_settings(self):
        with self.assertRaises(AccessError):
            self.env["res.config.settings"].with_user(self.manager).create({})

    def test_manager_cannot_create_user(self):
        with self.assertRaises(AccessError):
            self.env["res.users"].with_user(self.manager).create(
                {
                    "name": "Blocked",
                    "login": "blocked_user",
                    "email": "blocked@example.com",
                }
            )

    def test_manager_cannot_write_user(self):
        target = self.env["res.users"].create(
            {
                "name": "Target User",
                "login": "ohb_target_user",
                "email": "ohb_target@example.com",
            }
        )
        with self.assertRaises(AccessError):
            target.with_user(self.manager).write({"name": "Hacked"})

    def test_manager_cannot_write_groups(self):
        group = self.env.ref("ohb_roles.group_ohb_manager")
        with self.assertRaises(AccessError):
            group.with_user(self.manager).write({"name": "Hacked Group"})

    def test_manager_cannot_write_company_name(self):
        company = self.env.company
        with self.assertRaises(AccessError):
            company.with_user(self.manager).write({"name": "Hacked Company"})

    def test_manager_cannot_write_company_logo(self):
        company = self.env.company
        with self.assertRaises(AccessError):
            company.with_user(self.manager).write({"logo": False})

    def test_manager_cannot_write_ohb_brand_primary(self):
        if "ohb_brand_primary" not in self.env["res.company"]._fields:
            self.skipTest("ohb_brand not installed")
        company = self.env.company
        with self.assertRaises(AccessError):
            company.with_user(self.manager).write({"ohb_brand_primary": "#ff0000"})

    def test_manager_cannot_write_account_journal(self):
        journal = _fixture(
            self.env,
            "account.journal",
            {"name": "OHB Test Journal", "type": "general", "code": "OHBJ"},
        )
        with self.assertRaises(AccessError):
            journal.with_user(self.manager).write({"name": "Hacked Journal"})

    def test_manager_cannot_write_account_tax(self):
        tax = _fixture(
            self.env, "account.tax", {"name": "OHB Test Tax", "amount": 0, "type_tax_use": "sale"}
        )
        with self.assertRaises(AccessError):
            tax.with_user(self.manager).write({"name": "Hacked Tax"})

    def test_manager_cannot_write_account_account(self):
        account = _fixture(
            self.env,
            "account.account",
            {"name": "OHB Test Account", "code": "999OHB", "account_type": "asset_current"},
        )
        with self.assertRaises(AccessError):
            account.with_user(self.manager).write({"name": "Hacked Account"})

    def test_settings_menu_not_visible_to_manager(self):
        menu = self.env.ref("base.menu_administration")
        roots = self.env["ir.ui.menu"].with_user(self.manager).get_user_roots()
        self.assertNotIn(menu, roots, "Settings app must not be in the Manager app list")

    def test_manager_cannot_write_company_partner_identity(self):
        company = self.env.company
        partner = company.partner_id
        name, vat, street = company.name, partner.vat, partner.street
        logo = partner.sudo().image_1920
        for vals in (
            {"name": "Hacked Shop"},
            {"image_1920": TINY_IMAGE},
            {"vat": "HACKED123"},
            {"street": "Hacked Street 1"},
            {"active": False},
        ):
            with self.assertRaises(AccessError, msg=str(vals)):
                partner.with_user(self.manager).write(vals)
        company.invalidate_recordset()
        partner.invalidate_recordset()
        self.assertEqual(company.name, name)
        self.assertEqual(company.sudo().logo, logo)
        self.assertEqual(partner.vat, vat)
        self.assertEqual(partner.street, street)
        self.assertTrue(partner.active)

    def test_manager_can_write_unprotected_company_partner_field(self):
        partner = self.env.company.partner_id
        partner.with_user(self.manager).write({"ref": "OHB-REF"})
        self.assertEqual(partner.ref, "OHB-REF")

    def test_manager_can_write_ordinary_customer(self):
        customer = self.env["res.partner"].sudo().create({"name": "OHB Ordinary Customer"})
        customer.with_user(self.manager).write(
            {"name": "OHB Ordinary Renamed", "street": "Main 1", "active": True}
        )
        self.assertEqual(customer.name, "OHB Ordinary Renamed")

    def test_manager_cannot_manage_company_bank_accounts(self):
        bank = self.env["res.partner.bank"].with_user(self.manager)
        for operation in ("create", "write", "unlink"):
            self.assertFalse(bank.has_access(operation), operation)

    def test_manager_cannot_unlink_company_partner(self):
        partner = self.env.company.partner_id
        self.assertFalse(partner.with_user(self.manager).has_access("unlink"))

    def test_manager_invoice_access_is_read_only(self):
        move = self.env["account.move"].with_user(self.manager)
        self.assertTrue(move.has_access("read"))
        for operation in ("create", "write", "unlink"):
            self.assertFalse(move.has_access(operation), operation)

    def _partner_image_attachment(self, partner):
        partner.sudo().image_1920 = TINY_IMAGE
        return (
            self.env["ir.attachment"]
            .sudo()
            .search(
                [
                    ("res_model", "=", "res.partner"),
                    ("res_id", "=", partner.id),
                    ("res_field", "=", "image_1920"),
                ]
            )
        )

    def test_manager_cannot_change_company_logo_attachment(self):
        partner = self.env.company.partner_id
        logo = self._partner_image_attachment(partner)
        self.assertTrue(logo)
        before = logo.raw
        as_manager = logo.with_user(self.manager)
        with self.assertRaises(AccessError):
            as_manager.write({"raw": b"hacked"})
        with self.assertRaises(AccessError):
            as_manager.unlink()
        with self.assertRaises(AccessError):
            self.env["ir.attachment"].with_user(self.manager).create(
                {
                    "name": "logo",
                    "res_model": "res.partner",
                    "res_id": partner.id,
                    "res_field": "image_1920",
                    "raw": b"hacked",
                }
            )
        customer = self.env["res.partner"].sudo().create({"name": "OHB Logo Customer"})
        other = self._partner_image_attachment(customer)
        with self.assertRaises(AccessError):
            other.with_user(self.manager).write({"res_id": partner.id})
        self.assertTrue(logo.exists())
        self.assertEqual(logo.raw, before)

    def test_manager_cannot_create_logo_attachment_through_context_defaults(self):
        company = self.env["res.company"].sudo().create({"name": "OHB Logoless Co"})
        partner = company.partner_id
        partner.image_1920 = False
        self.assertFalse(partner.image_1920)
        attachments = (
            self.env["ir.attachment"]
            .with_user(self.manager)
            .with_context(
                default_res_model="res.partner",
                default_res_id=partner.id,
                default_res_field="image_1920",
            )
        )
        with self.assertRaises(AccessError):
            attachments.create({"name": "logo", "raw": b"hacked"})
        partner.invalidate_recordset()
        self.assertFalse(partner.image_1920)

    def test_manager_cannot_change_company_attachment_of_company_record(self):
        company = self.env.company
        attachment = (
            self.env["ir.attachment"]
            .sudo()
            .create(
                {
                    "name": "background",
                    "res_model": "res.company",
                    "res_id": company.id,
                    "res_field": "layout_background_image",
                    "raw": b"original",
                }
            )
        )
        with self.assertRaises(AccessError):
            attachment.with_user(self.manager).write({"raw": b"hacked"})
        with self.assertRaises(AccessError):
            attachment.with_user(self.manager).unlink()
        self.assertEqual(attachment.raw, b"original")

    def test_manager_can_attach_ordinary_file_and_change_customer_image(self):
        partner = self.env.company.partner_id
        attachment = (
            self.env["ir.attachment"]
            .with_user(self.manager)
            .create(
                {
                    "name": "note.txt",
                    "res_model": "res.partner",
                    "res_id": partner.id,
                    "raw": b"hello",
                }
            )
        )
        self.assertEqual(attachment.raw, b"hello")
        customer = self.env["res.partner"].sudo().create({"name": "OHB Image Customer"})
        customer.with_user(self.manager).write({"image_1920": TINY_IMAGE})
        self.assertTrue(customer.image_1920)

    def test_manager_cannot_set_company_address_through_first_contact(self):
        company = self.env["res.company"].sudo().create({"name": "OHB Fresh Co"})
        partner = company.partner_id
        self.assertFalse(partner.street)
        child = (
            self.env["res.partner"]
            .with_user(self.manager)
            .create(
                {
                    "name": "OHB Employee Contact",
                    "parent_id": partner.id,
                    "type": "other",
                    "street": "Contact Street 1",
                }
            )
        )
        child.with_user(self.manager)._handle_first_contact_creation()
        self.assertFalse(partner.street)
        child.sudo()._handle_first_contact_creation()
        self.assertEqual(partner.street, "Contact Street 1")

    def test_manager_can_confirm_sale_order(self):
        partner = self.env["res.partner"].sudo().create({"name": "OHB Test Customer"})
        product = (
            self.env["product.product"]
            .sudo()
            .create({"name": "OHB Test Product", "type": "consu", "list_price": 10.0})
        )
        order = (
            self.env["sale.order"]
            .with_user(self.manager)
            .create(
                {
                    "partner_id": partner.id,
                    "order_line": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "product_uom_qty": 1,
                                "price_unit": 10.0,
                            },
                        )
                    ],
                }
            )
        )
        order.with_user(self.manager).action_confirm()
        self.assertEqual(order.state, "sale")

    def test_manager_can_edit_product(self):
        product = (
            self.env["product.template"]
            .sudo()
            .create({"name": "OHB Edit Product", "list_price": 5.0})
        )
        product.with_user(self.manager).write({"name": "OHB Edited", "list_price": 9.0})
        self.assertEqual(product.name, "OHB Edited")

    def test_manager_can_update_stock_quantity(self):
        product = _storable_product(self.env, "OHB Stock Product")
        location = self.env.ref("stock.stock_location_stock")
        after_create, after_write = _adjust_stock(
            self.env, self.manager, product, location, 5.0, 10.0
        )
        self.assertEqual(after_create, 5.0)
        self.assertEqual(after_write, 10.0)

    def test_manager_can_work_crm_lead(self):
        partner = self.env["res.partner"].sudo().create({"name": "OHB Lead Partner"})
        lead = (
            self.env["crm.lead"]
            .with_user(self.manager)
            .create(
                {
                    "name": "OHB Test Lead",
                    "partner_id": partner.id,
                }
            )
        )
        lead.with_user(self.manager).write({"name": "OHB Updated Lead"})
        self.assertEqual(lead.name, "OHB Updated Lead")


@tagged("post_install", "-at_install")
class TestOwnerAccess(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        owner_group = cls.env.ref("ohb_roles.group_ohb_owner")
        cls.owner = cls.env["res.users"].create(
            {
                "name": "OHB Test Owner Full",
                "login": "ohb_test_owner_full",
                "email": "ohb_test_owner_full@example.com",
                "group_ids": [(6, 0, [owner_group.id])],
            }
        )

    def test_owner_can_create_user_and_assign_manager(self):
        manager_group = self.env.ref("ohb_roles.group_ohb_manager")
        new_user = (
            self.env["res.users"]
            .with_user(self.owner)
            .create(
                {
                    "name": "OHB Owned User",
                    "login": "ohb_owned_user",
                    "email": "ohb_owned@example.com",
                    "group_ids": [(6, 0, [manager_group.id])],
                }
            )
        )
        self.assertTrue(new_user.has_group("ohb_roles.group_ohb_manager"))

    def test_owner_can_write_company(self):
        company = self.env.company
        original_name = company.name
        company.with_user(self.owner).write({"name": "OHB Owner Changed Co"})
        self.assertEqual(company.name, "OHB Owner Changed Co")
        company.sudo().write({"name": original_name})

    def test_owner_can_write_account_journal(self):
        journal = _fixture(
            self.env,
            "account.journal",
            {"name": "OHB Test Journal", "type": "general", "code": "OHBJ"},
        )
        original = journal.name
        journal.with_user(self.owner).write({"name": "OHB Owner Changed Journal"})
        self.assertEqual(journal.name, "OHB Owner Changed Journal")
        journal.sudo().write({"name": original})

    def test_owner_can_write_account_tax(self):
        tax = _fixture(
            self.env, "account.tax", {"name": "OHB Test Tax", "amount": 0, "type_tax_use": "sale"}
        )
        original = tax.name
        tax.with_user(self.owner).write({"name": "OHB Owner Changed Tax"})
        self.assertEqual(tax.name, "OHB Owner Changed Tax")
        tax.sudo().write({"name": original})

    def test_owner_can_confirm_sale_order(self):
        partner = self.env["res.partner"].sudo().create({"name": "OHB Owner Customer"})
        product = (
            self.env["product.product"]
            .sudo()
            .create({"name": "OHB Owner Product", "type": "consu", "list_price": 20.0})
        )
        order = (
            self.env["sale.order"]
            .with_user(self.owner)
            .create(
                {
                    "partner_id": partner.id,
                    "order_line": [
                        (
                            0,
                            0,
                            {
                                "product_id": product.id,
                                "product_uom_qty": 1,
                                "price_unit": 20.0,
                            },
                        )
                    ],
                }
            )
        )
        order.with_user(self.owner).action_confirm()
        self.assertEqual(order.state, "sale")

    def test_owner_can_edit_product(self):
        product = (
            self.env["product.template"]
            .sudo()
            .create({"name": "OHB Owner Edit Product", "list_price": 15.0})
        )
        product.with_user(self.owner).write({"name": "OHB Owner Edited", "list_price": 25.0})
        self.assertEqual(product.name, "OHB Owner Edited")

    def test_owner_can_update_stock_and_work_lead(self):
        product = _storable_product(self.env, "OHB Owner Stock")
        location = self.env.ref("stock.stock_location_stock")
        after_create, after_write = _adjust_stock(self.env, self.owner, product, location, 3.0, 7.0)
        self.assertEqual(after_create, 3.0)
        self.assertEqual(after_write, 7.0)

        partner = self.env["res.partner"].sudo().create({"name": "OHB Owner Lead Partner"})
        lead = (
            self.env["crm.lead"]
            .with_user(self.owner)
            .create({"name": "OHB Owner Lead", "partner_id": partner.id})
        )
        lead.with_user(self.owner).write({"name": "OHB Owner Lead Updated"})
        self.assertEqual(lead.name, "OHB Owner Lead Updated")

    def test_settings_menu_visible_to_owner(self):
        menu = self.env.ref("base.menu_administration")
        roots = self.env["ir.ui.menu"].with_user(self.owner).get_user_roots()
        self.assertIn(menu, roots, "Settings app must be in the Owner app list")

    def test_owner_can_write_company_partner_identity(self):
        partner = self.env.company.partner_id
        original = partner.name
        partner.with_user(self.owner).write({"name": "OHB Owner Shop Name"})
        self.assertEqual(self.env.company.name, "OHB Owner Shop Name")
        partner.sudo().write({"name": original})

    def test_company_identity_fields_are_derived_from_company_model(self):
        fields_set = self.env["res.partner"]._ohb_company_identity_fields()
        for fname in ("name", "image_1920", "vat", "street", "email", "active", "parent_id"):
            self.assertIn(fname, fields_set)
        self.assertNotIn("comment", fields_set)

    def test_owner_can_change_logo_through_company(self):
        company = self.env.company
        before = company.partner_id.sudo().image_1920
        company.with_user(self.owner).write({"logo": TINY_IMAGE})
        self.assertNotEqual(company.partner_id.sudo().image_1920, before)

    def test_owner_can_open_settings(self):
        can_create = self.env["res.config.settings"].with_user(self.owner).has_access("create")
        self.assertTrue(can_create, "Owner must have create access on res.config.settings")


@tagged("post_install", "-at_install")
class TestSalesScreenGate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "ohb.sales.screen" not in cls.env:
            return
        cls.menu = cls.env.ref("ohb_sales_screen.menu_sales_screen_root")
        cls.manager = cls._user("ohb_screen_manager", "ohb_roles.group_ohb_manager")
        cls.owner = cls._user("ohb_screen_owner", "ohb_roles.group_ohb_owner")

    @classmethod
    def _user(cls, login, group_xmlid):
        return cls.env["res.users"].create(
            {
                "name": login,
                "login": login,
                "email": f"{login}@example.com",
                "group_ids": [(6, 0, [cls.env.ref(group_xmlid).id])],
            }
        )

    def setUp(self):
        super().setUp()
        if "ohb.sales.screen" not in self.env:
            self.skipTest("ohb_sales_screen not installed")

    def test_owner_sees_sales_screen_and_gets_figures(self):
        visible = self.env["ir.ui.menu"].with_user(self.owner)._visible_menu_ids()
        self.assertIn(self.menu.id, visible)
        figures = self.env["ohb.sales.screen"].with_user(self.owner).get_figures("today")
        self.assertIsInstance(figures, dict)

    def test_manager_does_not_see_sales_screen_and_is_refused(self):
        visible = self.env["ir.ui.menu"].with_user(self.manager)._visible_menu_ids()
        self.assertNotIn(self.menu.id, visible)
        with self.assertRaises(AccessError):
            self.env["ohb.sales.screen"].with_user(self.manager).get_figures("today")


@tagged("post_install", "-at_install")
class TestCountryPackGate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "ohb.country.pack" not in cls.env:
            return
        cls.manager = cls._user("ohb_pack_manager", "ohb_roles.group_ohb_manager")
        cls.owner = cls._user("ohb_pack_owner", "ohb_roles.group_ohb_owner")

    @classmethod
    def _user(cls, login, group_xmlid):
        return cls.env["res.users"].create(
            {
                "name": login,
                "login": login,
                "email": f"{login}@example.com",
                "group_ids": [(6, 0, [cls.env.ref(group_xmlid).id])],
            }
        )

    def setUp(self):
        super().setUp()
        if "ohb.country.pack" not in self.env:
            self.skipTest("ohb_country not installed")

    def test_manager_cannot_use_country_packs(self):
        company = self.env.company
        before = (company.country_id, company.currency_id, company.chart_template)
        pack = self.env["ohb.country.pack"].with_user(self.manager)
        with self.assertRaises(AccessError):
            pack.available()
        with self.assertRaises(AccessError):
            pack.applied()
        with self.assertRaises(AccessError):
            pack.apply("az")
        company.invalidate_recordset()
        self.assertEqual(before, (company.country_id, company.currency_id, company.chart_template))

    def test_owner_can_list_and_read_country_packs(self):
        pack = self.env["ohb.country.pack"].with_user(self.owner)
        self.assertIsInstance(pack.available(), list)
        applied = pack.applied()
        self.assertTrue(applied is False or isinstance(applied, str))
