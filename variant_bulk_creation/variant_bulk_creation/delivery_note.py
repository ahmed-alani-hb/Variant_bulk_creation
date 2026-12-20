"""Delivery Note / Sales Invoice helpers for populating total_pcs in Stock Ledger Entry.

total_pcs on Delivery Note Item and Sales Invoice Item is a free-entry field:
it is NOT derived from qty or the item's weight configuration. Whatever the
user types is copied as-is to the Stock Ledger Entry on submit.
"""

from __future__ import annotations

from typing import Optional

import frappe
from frappe import _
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


# ---------------------------------------------------------------------------
# Sales Order -> Delivery Note: deliver by pieces
# ---------------------------------------------------------------------------
#
# On Sales Order Item, pcs are stored in total_weight. When a Sales Order line
# has pcs, what is still to deliver is decided by pcs, not qty:
#   remaining pcs = SO pcs - pcs on submitted Delivery Notes (returns subtract)
# - Lines whose pcs are all delivered are left out of the Delivery Note.
# - Other lines get total_pcs = remaining pcs. Qty stays ERPNext's remaining
#   qty: the proposal delivers all remaining pcs, so it also takes all
#   remaining qty, which closes the Sales Order line exactly and never exceeds
#   the over-delivery limit. Both stay editable on the Delivery Note.
# Lines without pcs keep ERPNext's standard qty-based behaviour.


@frappe.whitelist()
def make_delivery_note(*args, **kwargs):
    """Override of ERPNext's Sales Order make_delivery_note."""
    from erpnext.selling.doctype.sales_order.sales_order import (
        make_delivery_note as erpnext_make_delivery_note,
    )

    doc = erpnext_make_delivery_note(*args, **kwargs)
    apply_remaining_pcs(doc)
    return doc


def _delivered_pcs(so_details) -> dict:
    """Pcs on submitted Delivery Notes per Sales Order Item (returns subtract)."""
    rows = frappe.get_all(
        "Delivery Note Item",
        filters={"so_detail": ["in", list(so_details)], "docstatus": 1},
        fields=["so_detail", "qty", "total_pcs"],
    )
    delivered = {}
    for row in rows:
        sign = -1 if flt(row.qty) < 0 else 1
        delivered[row.so_detail] = delivered.get(row.so_detail, 0) + sign * abs(flt(row.total_pcs))
    return delivered


def apply_remaining_pcs(doc) -> None:
    """Set total_pcs on a Delivery Note mapped from a Sales Order and drop
    lines whose pcs are already fully delivered."""
    items = doc.get("items") or []
    so_details = {row.so_detail for row in items if row.get("so_detail")}
    if not so_details:
        return

    so_pcs = {
        row.name: flt(row.total_weight)
        for row in frappe.get_all(
            "Sales Order Item",
            filters={"name": ["in", list(so_details)]},
            fields=["name", "total_weight"],
        )
    }
    delivered = _delivered_pcs(so_details)

    keep = []
    dropped = False
    for row in items:
        ordered = so_pcs.get(row.get("so_detail"))
        if not ordered or row.get("total_pcs"):
            # No pcs on the Sales Order line (qty-based), or a row that was
            # already on the Delivery Note with pcs entered: leave as is.
            keep.append(row)
            continue

        remaining = flt(ordered - delivered.get(row.so_detail, 0), row.precision("total_pcs"))
        if remaining <= 0:
            dropped = True
            continue

        row.total_pcs = remaining
        keep.append(row)

    if not keep:
        frappe.throw(_("All pieces of this Sales Order have already been delivered."))

    if dropped:
        for idx, row in enumerate(keep, start=1):
            row.idx = idx
        doc.set("items", keep)
        doc.run_method("calculate_taxes_and_totals")

    set_total_pcs(doc)
