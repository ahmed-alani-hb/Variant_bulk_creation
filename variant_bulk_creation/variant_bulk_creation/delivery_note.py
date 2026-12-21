"""Delivery Note / Sales Invoice helpers for populating total_pcs in Stock Ledger Entry.

total_pcs on Delivery Note Item and Sales Invoice Item is a free-entry field:
it is NOT derived from qty or the item's weight configuration. Whatever the
user types is copied as-is to the Stock Ledger Entry on submit.
"""

from __future__ import annotations

from typing import Optional

import frappe
from frappe.utils import flt

SUPPORTED_DOCTYPES = ("Delivery Note", "Sales Invoice")


def set_total_pcs(doc, _event: Optional[str] = None) -> None:
    """Set the document's total_pcs to the sum of its item rows' total_pcs."""

    if doc.doctype not in SUPPORTED_DOCTYPES:
        return

    doc.total_pcs = sum(flt(row.get("total_pcs")) for row in doc.get("items", []))


def populate_total_pcs_in_stock_ledger(doc, _event: Optional[str] = None) -> None:
    """Copy total_pcs from each item row to its Stock Ledger Entries.

    Runs on submit of Delivery Note, and of Sales Invoice when it updates stock
    (a Sales Invoice without "Update Stock" creates no Stock Ledger Entries).
    """

    if doc.doctype not in SUPPORTED_DOCTYPES:
        return

    if doc.doctype == "Sales Invoice" and not doc.get("update_stock"):
        return

    for item_row in doc.get("items", []):
        total_pcs = item_row.get("total_pcs")

        if not total_pcs:
            continue

        sle_list = frappe.get_all(
            "Stock Ledger Entry",
            filters={
                "voucher_type": doc.doctype,
                "voucher_no": doc.name,
                "item_code": item_row.item_code,
                "voucher_detail_no": item_row.name,
            },
            pluck="name",
        )

        for sle_name in sle_list:
            frappe.db.set_value("Stock Ledger Entry", sle_name, "total_pcs", total_pcs, update_modified=False)

