{
    "name": "Oh BOSs: Roles",
    "summary": "Manager and Owner roles for the shop; each implies standard Odoo groups",
    "version": "19.0.1.0.0",
    "license": "LGPL-3",
    "author": "Oh BOSs contributors",
    "website": "https://github.com/302-digital/Oh-BOSs",
    "category": "Hidden",
    "depends": ["sale", "crm", "stock", "account", "website"],
    "data": [
        "security/ohb_roles_security.xml",
        "data/ohb_roles_data.xml",
    ],
    "installable": True,
    "application": False,
}
