from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInstall(TransactionCase):
    def test_module_and_dependency_installed(self):
        modules = self.env["ir.module.module"].search(
            [("name", "in", ["ohb_niche_sample", "ohb_common"])]
        )
        self.assertEqual(
            {m.name: m.state for m in modules},
            {"ohb_niche_sample": "installed", "ohb_common": "installed"},
        )
