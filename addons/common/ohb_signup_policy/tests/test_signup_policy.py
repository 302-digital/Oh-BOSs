from odoo.tests import TransactionCase, tagged
from odoo.tools import convert_file

DATA_FILE = "data/ir_config_parameter_data.xml"
PARAM = "auth_signup.invitation_scope"


@tagged("post_install", "-at_install")
class TestSignupPolicy(TransactionCase):
    def setUp(self):
        super().setUp()
        self.params = self.env["ir.config_parameter"].sudo()

    def _load(self, mode):
        convert_file(self.env, "ohb_signup_policy", DATA_FILE, {}, mode)

    def test_sign_up_closed_after_install(self):
        self.assertEqual(self.params.get_param(PARAM), "b2b")
        self.assertEqual(self.env["res.users"]._get_signup_invitation_scope(), "b2b")

    def test_install_mode_closes_sign_up(self):
        self.params.set_param(PARAM, "b2c")
        self._load("init")
        self.assertEqual(self.params.get_param(PARAM), "b2b")

    def test_update_mode_keeps_owner_choice(self):
        self.params.set_param(PARAM, "b2c")
        self._load("update")
        self.assertEqual(self.params.get_param(PARAM), "b2c")

    def test_auto_install_flag(self):
        module = self.env["ir.module.module"].search([("name", "=", "ohb_signup_policy")])
        self.assertTrue(module.auto_install)
