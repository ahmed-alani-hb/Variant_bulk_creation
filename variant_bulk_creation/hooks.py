from . import __version__ as app_version

app_name = "variant_bulk_creation"
app_title = "Variant Bulk Creation"
app_publisher = "Custom"
app_description = "Bulk creation tools for Item Variants"
app_email = "support@example.com"
app_license = "MIT"

"""Default hook configuration for the Variant Bulk Creation app."""

# After install hook to setup permissions
after_install = "variant_bulk_creation.variant_bulk_creation.setup_permissions.setup_item_attribute_value_permissions"

# Jinja environment: make render_item_image available in print formats
jenv = {
    "methods": [
        "variant_bulk_creation.variant_bulk_creation.jinja_utils.render_item_image",
    ]
}

doctype_js = {
    "Sales Order": ["public/js/sales_order.js", "public/js/powder_code_color.js"],
    "Work Order": "public/js/work_order.js",
    "Stock Entry": "public/js/stock_entry.js",
    "BOM": "public/js/bom.js",
    "Stock Reconciliation": "public/js/stock_reconciliation.js",
    "Delivery Note": "public/js/sales_pcs_total.js",
    "Sales Invoice": "public/js/sales_pcs_total.js",
    "Item Attribute": "public/js/item_attribute.js",
}

# Sales Order -> Delivery Note / Sales Invoice by pieces (see pcs_fulfilment.py)
override_whitelisted_methods = {
    "erpnext.selling.doctype.sales_order.sales_order.make_delivery_note":
        "variant_bulk_creation.variant_bulk_creation.pcs_fulfilment.make_delivery_note",
    "erpnext.selling.doctype.sales_order.sales_order.make_sales_invoice":
        "variant_bulk_creation.variant_bulk_creation.pcs_fulfilment.make_sales_invoice",
}

_PCS = "variant_bulk_creation.variant_bulk_creation.pcs_fulfilment"

doc_events = {
    "Sales Order": {
        "before_validate": "variant_bulk_creation.variant_bulk_creation.sales_order.stash_total_pcs",
        "validate": "variant_bulk_creation.variant_bulk_creation.sales_order.ensure_sales_order_variants",
        "before_save": "variant_bulk_creation.variant_bulk_creation.sales_order.restore_total_pcs",
        "before_submit": "variant_bulk_creation.variant_bulk_creation.sales_order.restore_total_pcs",
        "on_submit": "variant_bulk_creation.variant_bulk_creation.sales_order.restore_total_pcs_and_save",
        "on_update_after_submit": "variant_bulk_creation.variant_bulk_creation.sales_order.restore_total_pcs_and_save",
    },
    "Work Order": {
        "before_save": "variant_bulk_creation.variant_bulk_creation.work_order.populate_total_pcs_from_sales_order",
    },
    "Stock Entry": {
        "before_save": "variant_bulk_creation.variant_bulk_creation.work_order.populate_total_pcs_in_stock_entry",
        "on_submit": "variant_bulk_creation.variant_bulk_creation.stock_entry.populate_total_pcs_in_stock_ledger",
    },
    "Delivery Note": {
        "validate": "variant_bulk_creation.variant_bulk_creation.delivery_note.set_total_pcs",
        "before_submit": f"{_PCS}.install_pcs_limit_check",
        "before_cancel": f"{_PCS}.install_pcs_limit_check",
        "on_submit": [
            "variant_bulk_creation.variant_bulk_creation.delivery_note.populate_total_pcs_in_stock_ledger",
            f"{_PCS}.update_sales_order_status",
        ],
        "on_cancel": f"{_PCS}.update_sales_order_status",
    },
    "Sales Invoice": {
        "validate": "variant_bulk_creation.variant_bulk_creation.delivery_note.set_total_pcs",
        "before_submit": f"{_PCS}.install_pcs_limit_check",
        "before_cancel": f"{_PCS}.install_pcs_limit_check",
        "on_submit": [
            "variant_bulk_creation.variant_bulk_creation.delivery_note.populate_total_pcs_in_stock_ledger",
            f"{_PCS}.update_sales_order_status",
        ],
        "on_cancel": f"{_PCS}.update_sales_order_status",
    },
    "Stock Reconciliation": {
        "on_submit": "variant_bulk_creation.variant_bulk_creation.stock_reconciliation.populate_total_pcs_in_stock_ledger",
    },
    "Item Attribute": {
        "validate": "variant_bulk_creation.variant_bulk_creation.item_attribute.validate_hex_colors",
    },
}

fixtures = [
    {
        "dt": "Custom Field",
        "filters": [["name", "in", [
            "Sales Order Item-template_item",
            "Sales Order Item-powder_code",
            "Sales Order Item-length",
            "Sales Order Item-sticker",
            "Sales Order Item-manual_qty",
            "Sales Order Item-recalculate_qty",
            "Item-weight_config_section",
            "Item-weight_per_meter_with_sticker",
            "Item-weight_per_meter_no_sticker",
            "Work Order Item-total_pcs",
            "Stock Entry Detail-total_pcs",
            "Stock Entry Detail-template_item",
            "Stock Entry Detail-sticker",
            "Stock Entry Detail-length",
            "Stock Entry Detail-powder_code",
            "Stock Ledger Entry-total_pcs",
            "Delivery Note Item-total_pcs",
            "Sales Invoice Item-total_pcs",
            "Delivery Note-total_pcs",
            "Sales Invoice-total_pcs",
            "BOM Item-total_pcs",
            "BOM-total_pcs",
            "BOM-department",
            "Work Order-total_pcs",
            "Work Order-total_pcs_produced",
            "Work Order-department",
            "Stock Reconciliation Item-template_item",
            "Stock Reconciliation Item-sticker",
            "Stock Reconciliation Item-length",
            "Stock Reconciliation Item-powder_code",
            "Stock Reconciliation Item-total_pcs",
            "Item Attribute-is_color",
            "Item Attribute Value-hex_color",
        ]]],
    },
    {
        "dt": "Print Format",
        "filters": [["name", "=", "Sales Order - VBC"]],
    },
    {
        "dt": "Custom DocPerm",
        "filters": [
            ["parent", "=", "Item Attribute Value"],
            ["role", "in", [
                "Sales User",
                "Sales Manager",
                "Stock User",
                "Stock Manager",
                "Manufacturing User",
                "Manufacturing Manager"
            ]]
        ],
    }
]
