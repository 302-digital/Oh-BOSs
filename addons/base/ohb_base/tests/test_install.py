from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInstall(TransactionCase):
    def test_module_and_dependency_installed(self):
        modules = self.env["ir.module.module"].search([("name", "in", ["ohb_base", "base"])])
        self.assertEqual(
            {m.name: m.state for m in modules},
            {"ohb_base": "installed", "base": "installed"},
        )
