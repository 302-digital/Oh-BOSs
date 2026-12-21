{
    "name": "Oh BOSs Brand",
    "summary": "Shop name, logo, icon, palette and fonts for the back office, login page and app",
    "version": "19.0.1.0.0",
    "category": "Themes/Backend",
    "license": "LGPL-3",
    "author": "Oh BOSs contributors",
    "website": "https://github.com/302-digital/Oh-BOSs",
    "depends": ["web", "web_responsive"],
    "data": [
        "security/ir.model.access.csv",
        "data/brand_palette_data.xml",
        "data/brand_assets_data.xml",
        "views/webclient_templates.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web._assets_primary_variables": [
            ("prepend", "ohb_brand/static/src/scss/primary_variables.scss"),
            ("prepend", "ohb_brand/static/src/scss/palette.scss"),
        ],
        "web.assets_backend": [
            "ohb_brand/static/src/scss/fonts.scss",
            "ohb_brand/static/src/scss/tokens.scss",
            "ohb_brand/static/src/scss/backend.scss",
            "ohb_brand/static/src/js/brand.js",
            "ohb_brand/static/src/xml/navbar_logo.xml",
        ],
        "web.assets_frontend": [
            "ohb_brand/static/src/scss/fonts.scss",
            "ohb_brand/static/src/scss/tokens.scss",
            "ohb_brand/static/src/scss/login.scss",
        ],
    },
    "installable": True,
    "application": False,
}
