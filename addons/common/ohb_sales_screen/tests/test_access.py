from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import ALL_CONVERTED, MANAGER_GROUPS, SalesScreenCase


@tagged("post_install", "-at_install")
class TestAccess(SalesScreenCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other_company = cls._create_company("Screen Second Shop", cls.azn)
        cls.both_manager = cls._create_user(
            "screen_both_manager",
            MANAGER_GROUPS,
            cls.company,
            companies=cls.company | cls.other_company,
        )
        cls.employee = cls._create_user("screen_employee", "base.group_user", cls.company)
        cls.salesman = cls._create_user(
            "screen_salesman", "base.group_user,sales_team.group_sale_salesman", cls.company
        )
        cls.all_leads = cls._create_user(
            "screen_all_leads",
            "base.group_user,sales_team.group_sale_salesman_all_leads",
            cls.company,
        )

    def test_manager_gets_figures_with_own_rights(self):
        self.assertFalse(self.manager.has_group("stock.group_stock_user"))
        product = self._product("Access Product")
        order = self._order([(product, 1, 12.0)])
        data = self._figures("30d")
        self.assertEqual(data["company"]["id"], self.company.id)
        self.assertEqual(data["orders"]["count"], 1)
        self.assertEqual(self._search("sale.order", data["orders"]["domain"]), order)
        self.assertEqual(data["stock"]["out_count"], 1)

    def test_users_without_the_group_are_refused(self):
        for user in (self.employee, self.salesman, self.all_leads):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self._figures("30d", user=user)

    def test_unknown_period(self):
        with self.assertRaises(UserError):
            self._figures("year")

    def test_other_company_never_leaks(self):
        product = self._product("Own Product")
        own = self._order([(product, 1, 10.0)])
        other_product = self._product("Second Product", company=self.other_company)
        other_partner = self.env["res.partner"].create({"name": "Second Customer"})
        self._order([(other_product, 1, 1000.0)], company=self.other_company, partner=other_partner)
        self._order(
            [(other_product, 1, 500.0)],
            company=self.other_company,
            partner=other_partner,
            state="draft",
        )
        self._lead("Second Lead", company=self.other_company)

        screen = (
            self.env["ohb.sales.screen"]
            .with_user(self.both_manager)
            .with_context(allowed_company_ids=[self.company.id, self.other_company.id])
        )
        data = screen.get_figures("30d")
        self.assertEqual(data["company"]["id"], self.company.id)
        self.assertEqual(
            data["revenue"]["30d"],
            {"amount": 10.0, "order_count": 1, "order_count_label": "1 order", **ALL_CONVERTED},
        )
        self.assertEqual((data["carts"]["count"], data["carts"]["amount"]), (0, 0.0))
        self.assertEqual([row["product_id"] for row in data["top_products"]], [product.id])
        self.assertEqual([row["product_id"] for row in data["stock"]["rows"]], [product.id])
        orders = self._search(
            "sale.order",
            data["orders"]["domain"],
            user=self.both_manager,
            allowed_company_ids=[self.company.id, self.other_company.id],
        )
        self.assertEqual(orders, own)

        second = screen.with_context(allowed_company_ids=[self.other_company.id]).get_figures()
        self.assertEqual(second["company"]["id"], self.other_company.id)
        self.assertEqual(
            second["revenue"]["30d"],
            {"amount": 1000.0, "order_count": 1, "order_count_label": "1 order", **ALL_CONVERTED},
        )

        with self.assertRaises(AccessError):
            self.env["ohb.sales.screen"].with_user(self.manager).with_context(
                allowed_company_ids=[self.other_company.id]
            ).get_figures("30d")

    def test_menu_visibility(self):
        menu = self.env.ref("ohb_sales_screen.menu_sales_screen_root")
        Menu = self.env["ir.ui.menu"]
        self.assertIn(menu.id, Menu.with_user(self.manager).load_menus(False))
        self.assertNotIn(menu.id, Menu.with_user(self.employee).load_menus(False))
