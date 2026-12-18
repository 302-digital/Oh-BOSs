{
    "name": "Oh BOSs Sales Screen",
    "summary": "Phone-first sales screen for the shop owner",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "Oh BOSs contributors",
    "website": "https://github.com/302-digital/Oh-BOSs",
    "depends": ["ohb_common", "sale_crm", "sale_stock"],
    "data": [
        "views/ohb_sales_screen_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ohb_sales_screen/static/src/sales_screen/sales_screen.js",
            "ohb_sales_screen/static/src/sales_screen/sales_screen.xml",
            "ohb_sales_screen/static/src/sales_screen/sales_screen.scss",
        ],
    },
    "installable": True,
    "application": False,
}
