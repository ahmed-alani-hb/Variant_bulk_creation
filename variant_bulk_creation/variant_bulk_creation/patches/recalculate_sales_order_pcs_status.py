# SPDX-License-Identifier: MIT
"""Recalculate % Delivered / % Billed and status of existing Sales Orders
from pieces (pcs), for orders that have at least one line with pcs.

New Delivery Notes / Sales Invoices keep these up to date; this brings
orders created before the pcs-based logic in line once.
"""

from __future__ import annotations

import frappe
from frappe.utils.fixtures import sync_fixtures

from variant_bulk_creation.variant_bulk_creation.pcs_fulfilment import (
    update_sales_order_percentages,
)


def execute():
    # migrate syncs fixtures after patches; the pcs columns on Delivery Note
    # Item / Sales Invoice Item must exist before they are read.
    sync_fixtures("variant_bulk_creation")

    so_names = frappe.get_all(
        "Sales Order Item",
        filters={"docstatus": 1, "parenttype": "Sales Order", "total_weight": [">", 0]},
        pluck="parent",
        distinct=True,
    )

    failed = []
    for so_name in so_names:
        try:
            update_sales_order_percentages(so_name, notify=False)
        except Exception:
            failed.append(so_name)
            frappe.log_error(
                title="Variant Bulk Creation - recalculate Sales Order pcs status",
                message=f"{so_name}\n\n{frappe.get_traceback()}",
            )

    frappe.db.commit()
    print(f"Recalculated {len(so_names) - len(failed)} Sales Orders by pcs; {len(failed)} failed (see Error Log).")
