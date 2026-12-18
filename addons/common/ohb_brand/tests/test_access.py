from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install")
class TestBrandAccess(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("base.main_company")
        cls.neutral = cls.env.ref("ohb_brand.palette_neutral")
        cls.internal = new_test_user(cls.env, login="ohb_brand_internal")
        cls.system = new_test_user(cls.env, login="ohb_brand_system", groups="base.group_system")
        cls.denied = [cls.internal]
        manager_group = cls.env.ref("ohb_roles.group_ohb_manager", raise_if_not_found=False)
        if manager_group:
            cls.denied.append(
                new_test_user(
                    cls.env, login="ohb_brand_manager", groups="ohb_roles.group_ohb_manager"
                )
            )

    @mute_logger(
        "odoo.models", "odoo.addons.base.models.ir_model", "odoo.addons.base.models.ir_rule"
    )
    def test_denied_users_cannot_change_brand(self):
        for user in self.denied:
            with self.subTest(user=user.login):
                company = self.company.with_user(user)
                self.assertTrue(company._ohb_brand_name())
                self.assertEqual(
                    set(company._ohb_brand_tokens()), set(self.company._ohb_brand_tokens())
                )
                with self.assertRaises(AccessError):
                    company.write({"ohb_brand_primary": "#aa0000"})
                with self.assertRaises(AccessError):
                    company.write({"ohb_brand_name": "Shop"})
                with self.assertRaises(AccessError):
                    company.ohb_brand_apply_palette(self.neutral)
                with self.assertRaises(AccessError):
                    company.ohb_brand_reset()

    @mute_logger(
        "odoo.models", "odoo.addons.base.models.ir_model", "odoo.addons.base.models.ir_rule"
    )
    def test_denied_users_cannot_change_presets(self):
        for user in self.denied:
            with self.subTest(user=user.login):
                Palette = self.env["ohb.brand.palette"].with_user(user)
                self.assertIn(self.neutral, Palette.search([]))
                with self.assertRaises(AccessError):
                    Palette.create({"name": "Mine"})
                with self.assertRaises(AccessError):
                    self.neutral.with_user(user).write({"primary_color": "#aa0000"})
                with self.assertRaises(AccessError):
                    self.neutral.with_user(user).unlink()

    @mute_logger(
        "odoo.models", "odoo.addons.base.models.ir_model", "odoo.addons.base.models.ir_rule"
    )
    def test_denied_users_cannot_open_brand_settings(self):
        for user in self.denied:
            with self.subTest(user=user.login):
                Settings = self.env["res.config.settings"].with_user(user)
                for operation in ("read", "create", "write"):
                    with self.assertRaises(AccessError):
                        Settings.check_access(operation)

    def test_system_user_can_change_brand(self):
        company = self.company.with_user(self.system)
        company.write({"ohb_brand_primary": "#aa0000", "ohb_brand_name": "Shop"})
        self.assertEqual(self.company.ohb_brand_primary, "#aa0000")
        self.assertTrue(self.company.ohb_brand_customized)
        company.ohb_brand_reset()
        self.assertEqual(self.company.ohb_brand_primary, self.neutral.primary_color)
        palette = self.env["ohb.brand.palette"].with_user(self.system).create({"name": "Mine"})
        palette.write({"primary_color": "#123456"})
        company.ohb_brand_apply_palette(palette)
        self.assertEqual(self.company.ohb_brand_primary, "#123456")
        palette.unlink()

    def test_system_user_can_save_brand_settings(self):
        Settings = self.env["res.config.settings"].with_user(self.system)
        for operation in ("read", "create", "write"):
            Settings.check_access(operation)
        admin = self.env.ref("base.user_admin")
        self.assertTrue(admin.has_group("base.group_system"))
        settings = (
            self.env["res.config.settings"]
            .with_user(admin)
            .create({"ohb_brand_name": "Settings Shop", "ohb_brand_text": "#101010"})
        )
        self.assertEqual(self.company.ohb_brand_name, "Settings Shop")
        self.assertEqual(self.company.ohb_brand_text, "#101010")
        settings.action_ohb_brand_reset()
        self.assertEqual(self.company.ohb_brand_text, self.neutral.text_color)
