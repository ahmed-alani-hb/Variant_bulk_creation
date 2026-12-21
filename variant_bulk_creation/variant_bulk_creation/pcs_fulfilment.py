"""Deliver and bill Sales Orders by pieces (pcs) instead of qty.

On Sales Order Item, pcs are stored in ``total_weight``; on Delivery Note Item
and Sales Invoice Item in ``total_pcs``. For a Sales Order line that has pcs:

* Creating a Delivery Note / Sales Invoice from the Sales Order proposes the
  remaining pcs, with qty = remaining pcs x (line qty / line pcs). Lines whose
  qty is used up but still have pcs are added; lines whose pcs are all
  delivered / billed are left out.
* The over-delivery / over-billing limit is checked on pcs (ERPNext's
  allowance % applies) instead of qty / amount.
* The Sales Order's % Delivered / % Billed and status are calculated from pcs.

Lines without pcs keep ERPNext's standard qty / amount behaviour.

Delivered pcs = Delivery Notes + Sales Invoices with Update Stock.
Billed pcs    = Sales Invoices (including those made from Delivery Notes).
Only submitted documents count; returns subtract (credit notes only when
they update the Sales Order's billed amount, as in ERPNext). Rows without pcs
count as their qty's share of the line's pcs.
"""

from __future__ import annotations

from typing import Optional

import frappe
from frappe import _
from frappe.utils import cstr, flt

from variant_bulk_creation.variant_bulk_creation.delivery_note import set_total_pcs

SO_METHODS = "erpnext.selling.doctype.sales_order.sales_order"
COMPLETE_PERCENTAGE = 99.999999
EPSILON = 0.001

DELIVERY = "delivery"
BILLING = "billing"


# ---------------------------------------------------------------------------
# Pcs bookkeeping
# ---------------------------------------------------------------------------


def _so_pcs_lines(so_details) -> dict:
    """{so_detail: Sales Order Item row} for lines that have pcs."""
    so_details = [d for d in set(so_details) if d]
    if not so_details:
        return {}
    rows = frappe.get_all(
        "Sales Order Item",
        filters={"name": ["in", so_details]},
        fields=["name", "parent", "item_code", "qty", "total_weight"],
    )
    return {row.name: row for row in rows if flt(row.total_weight) > 0}


def _signed_pcs_by_so_detail(item_doctype: str, so_details, update_stock_only=False, billing=False) -> dict:
    """Sum of pcs per so_detail on submitted documents; returns subtract.

    A row without pcs (e.g. documents made before pcs existed on them) counts
    as its qty's share of the Sales Order line's pcs:
    stock_qty x line pcs / line stock_qty.
    For billing, a credit note counts only when it updates the Sales Order's
    billed amount, as in ERPNext.
    """
    if not so_details:
        return {}

    parent_doctype = item_doctype.replace(" Item", "")
    item = frappe.qb.DocType(item_doctype)
    parent = frappe.qb.DocType(parent_doctype)
    so_item = frappe.qb.DocType("Sales Order Item")
    query = (
        frappe.qb.from_(item)
        .join(parent)
        .on(parent.name == item.parent)
        .join(so_item)
        .on(so_item.name == item.so_detail)
        .select(
            item.so_detail,
            item.qty,
            item.stock_qty,
            item.total_pcs,
            so_item.stock_qty.as_("so_stock_qty"),
            so_item.total_weight.as_("so_pcs"),
        )
        .where(item.so_detail.isin(list(so_details)))
        .where(parent.docstatus == 1)
    )
    if update_stock_only:
        query = query.where(parent.update_stock == 1)
    if billing and frappe.db.has_column(parent_doctype, "update_billed_amount_in_sales_order"):
        query = query.where((parent.is_return == 0) | (parent.update_billed_amount_in_sales_order == 1))

    done = {}
    for so_detail, qty, stock_qty, pcs, so_stock_qty, so_pcs in query.run():
        pcs = abs(flt(pcs))
        if not pcs and flt(so_stock_qty):
            pcs = abs(flt(stock_qty)) * flt(so_pcs) / flt(so_stock_qty)
        sign = -1 if flt(qty) < 0 else 1
        done[so_detail] = done.get(so_detail, 0) + sign * pcs
    return done


def delivered_pcs(so_details) -> dict:
    done = _signed_pcs_by_so_detail("Delivery Note Item", so_details)
    for so_detail, pcs in _signed_pcs_by_so_detail(
        "Sales Invoice Item", so_details, update_stock_only=True
    ).items():
        done[so_detail] = done.get(so_detail, 0) + pcs
    return done


def billed_pcs(so_details) -> dict:
    return _signed_pcs_by_so_detail("Sales Invoice Item", so_details, billing=True)


# ---------------------------------------------------------------------------
# 1. Mapping: Sales Order -> Delivery Note / Sales Invoice
# ---------------------------------------------------------------------------


@frappe.whitelist()
def make_delivery_note(source_name, *args, **kwargs):
    """Override of ERPNext's Sales Order make_delivery_note."""
    doc = frappe.get_attr(f"{SO_METHODS}.make_delivery_note")(source_name, *args, **kwargs)
    _apply_remaining_pcs(doc, source_name, DELIVERY, _skip_item_mapping(args, kwargs))
    return doc


@frappe.whitelist()
def make_sales_invoice(source_name, *args, **kwargs):
    """Override of ERPNext's Sales Order make_sales_invoice."""
    doc = frappe.get_attr(f"{SO_METHODS}.make_sales_invoice")(source_name, *args, **kwargs)
    _apply_remaining_pcs(doc, source_name, BILLING, _skip_item_mapping(args, kwargs))
    return doc


def _is_selected(so_item) -> bool:
    """Respect the item / delivery-date selection made in the UI."""
    args = frappe.flags.args or {}
    filtered = args.get("filtered_children") or []
    if filtered and so_item.name not in filtered:
        return False
    dates = args.get("delivery_dates") or []
    if dates and cstr(so_item.delivery_date) not in dates:
        return False
    return True


def _add_missing_lines(doc, source_name: str, mode: str) -> None:
    """Add Sales Order lines with pcs left that ERPNext skipped because their
    qty / amount was already used up."""
    from frappe.model.mapper import get_mapped_doc

    so_items = frappe.get_all(
        "Sales Order Item",
        filters={"parent": source_name, "total_weight": [">", 0]},
        fields=["name", "delivery_date", "delivered_by_supplier", "total_weight"],
    )
    present = {row.get("so_detail") for row in doc.get("items") or []}
    candidates = [
        row
        for row in so_items
        if row.name not in present
        and _is_selected(row)
        and not (mode == DELIVERY and row.delivered_by_supplier)
    ]
    if not candidates:
        return

    done = (delivered_pcs if mode == DELIVERY else billed_pcs)([r.name for r in candidates])
    missing = {r.name for r in candidates if flt(r.total_weight) - done.get(r.name, 0) > EPSILON}
    if not missing:
        return

    # Map into a throwaway document and copy only its rows, so the header of
    # the document ERPNext built is left untouched.
    item_doctype = f"{doc.doctype} Item"
    parent_link = "against_sales_order" if mode == DELIVERY else "sales_order"
    extra = get_mapped_doc(
        "Sales Order",
        source_name,
        {
            "Sales Order": {"doctype": doc.doctype, "validation": {"docstatus": ["=", 1]}},
            "Sales Order Item": {
                "doctype": item_doctype,
                "field_map": {"rate": "rate", "name": "so_detail", "parent": parent_link},
                "condition": lambda d: d.name in missing,
            },
        },
    )
    for row in extra.get("items") or []:
        values = row.as_dict()
        for key in ("name", "idx", "parent", "parentfield", "parenttype", "docstatus", "__islocal"):
            values.pop(key, None)
        doc.append("items", values)


def _skip_item_mapping(args, kwargs) -> bool:
    """ERPNext v14 passes skip_item_mapping as an argument, v15+ in kwargs."""
    values = list(args) + list(kwargs.values())
    if kwargs.get("skip_item_mapping"):
        return True
    for value in values:
        if isinstance(value, str) and value.startswith("{"):
            try:
                value = frappe.parse_json(value)
            except Exception:
                continue
        if isinstance(value, dict) and value.get("skip_item_mapping"):
            return True
    # v14: make_delivery_note(source_name, target_doc=None, skip_item_mapping=False)
    return len(args) >= 2 and args[1] is True


def _apply_remaining_pcs(doc, source_name: str, mode: str, skip_item_mapping=False) -> None:
    if not skip_item_mapping:
        _add_missing_lines(doc, source_name, mode)

    items = doc.get("items") or []
    lines = _so_pcs_lines(row.get("so_detail") for row in items)
    if not lines:
        return

    done = (delivered_pcs if mode == DELIVERY else billed_pcs)(lines.keys())

    # Rows to fill, grouped by Sales Order line (ERPNext can split one line
    # into several rows, e.g. per stock reservation).
    groups = {}
    for row in items:
        if row.get("so_detail") in lines and not row.get("total_pcs"):
            groups.setdefault(row.so_detail, []).append(row)

    drop = set()
    for so_detail, rows in groups.items():
        line = lines[so_detail]
        remaining = flt(flt(line.total_weight) - done.get(so_detail, 0), rows[0].precision("total_pcs"))
        if remaining <= EPSILON:
            drop.update(id(row) for row in rows)
            continue

        qty_per_pcs = flt(line.qty) / flt(line.total_weight)
        if len(rows) == 1:
            row = rows[0]
            row.total_pcs = remaining
            row.qty = flt(remaining * qty_per_pcs, row.precision("qty"))
            row.stock_qty = flt(row.qty * (flt(row.conversion_factor) or 1), row.precision("stock_qty"))
        else:
            # Keep ERPNext's qty split, share the pcs in proportion to it.
            total_qty = sum(flt(r.qty) for r in rows) or 1
            for row in rows:
                row.total_pcs = flt(remaining * flt(row.qty) / total_qty, row.precision("total_pcs"))

    keep = [row for row in items if id(row) not in drop]
    if not keep:
        if mode == DELIVERY:
            frappe.throw(_("All pieces of this Sales Order have already been delivered."))
        frappe.throw(_("All pieces of this Sales Order have already been billed."))

    for idx, row in enumerate(keep, start=1):
        row.idx = idx
    doc.set("items", keep)

    if hasattr(doc, "set_missing_values"):
        doc.run_method("set_missing_values")
    doc.run_method("calculate_taxes_and_totals")
    set_total_pcs(doc)


# ---------------------------------------------------------------------------
# 2. Limits: pcs instead of qty / amount for pcs lines
# ---------------------------------------------------------------------------


def install_pcs_limit_check(doc, _event: Optional[str] = None) -> None:
    """before_submit / before_cancel of Delivery Note and Sales Invoice.

    ERPNext checks over-delivery / over-billing in validate_qty() during
    on_submit / on_cancel. For this document only, wrap it so that rows of
    Sales Order lines with pcs are checked on pcs, and all other rows keep
    ERPNext's standard check.
    """
    if "validate_qty" in doc.__dict__:
        return

    original = doc.validate_qty  # bound method of the controller class

    def validate_qty():
        lines = _so_pcs_lines(row.get("so_detail") for row in doc.get("items") or [])
        hidden = []
        try:
            # Hide the Sales Order link of pcs rows from ERPNext's check.
            for row in doc.get("items") or []:
                if row.get("so_detail") in lines:
                    hidden.append((row, row.so_detail))
                    row.so_detail = None
            original()
        finally:
            for row, so_detail in hidden:
                row.so_detail = so_detail

        if lines and doc.docstatus == 1 and not doc.get("is_return"):
            _check_pcs_limits(doc, lines)

    doc.validate_qty = validate_qty


def _allowance(item_code: str, qty_or_amount: str) -> float:
    from erpnext.controllers.status_updater import get_allowance_for

    result = get_allowance_for(item_code, qty_or_amount=qty_or_amount)
    return flt(result[0] if isinstance(result, (tuple, list)) else result)


def _check_pcs_limits(doc, lines: dict) -> None:
    checks = []
    if doc.doctype == "Delivery Note" or doc.get("update_stock"):
        checks.append((DELIVERY, delivered_pcs(lines.keys()), "qty", _("delivered")))
    if doc.doctype == "Sales Invoice":
        checks.append((BILLING, billed_pcs(lines.keys()), "amount", _("billed")))

    for row in doc.get("items") or []:
        line = lines.get(row.get("so_detail"))
        if not line:
            continue
        ordered = flt(line.total_weight)
        for _mode, done, allowance_type, label in checks:
            allowance = _allowance(line.item_code, allowance_type)
            max_allowed = ordered * (100 + allowance) / 100
            over = flt(done.get(line.name, 0) - max_allowed, 3)
            if over > 0.01:
                frappe.throw(
                    _(
                        "Row #{0}: Item {1} would be {2} {3} pcs more than the {4} pcs on Sales Order {5}. Reduce Total Pieces by {3}."
                    ).format(
                        row.idx,
                        frappe.bold(line.item_code),
                        label,
                        frappe.bold(over),
                        flt(ordered, 3),
                        frappe.bold(line.parent),
                    ),
                    title=_("Pieces Limit Crossed"),
                )


# ---------------------------------------------------------------------------
# 3. Sales Order % Delivered / % Billed and status from pcs
# ---------------------------------------------------------------------------


def update_sales_order_status(doc, _event: Optional[str] = None) -> None:
    """on_submit / on_cancel of Delivery Note and Sales Invoice: recalculate
    the linked Sales Orders' percentages from pcs (after ERPNext's own update)."""
    so_names = {
        row.get("against_sales_order") or row.get("sales_order")
        for row in doc.get("items") or []
        if row.get("so_detail")
    }
    for so_name in filter(None, so_names):
        update_sales_order_percentages(so_name)


def _status(percent: float, keyword: str) -> str:
    if percent < 0.001:
        return f"Not {keyword}"
    if percent >= COMPLETE_PERCENTAGE:
        return f"Fully {keyword}"
    return f"Partly {keyword}"


def update_sales_order_percentages(so_name: str, notify: bool = True) -> None:
    items = frappe.get_all(
        "Sales Order Item",
        filters={"parent": so_name, "parenttype": "Sales Order"},
        fields=["name", "qty", "delivered_qty", "amount", "billed_amt", "total_weight"],
    )
    pcs_lines = [row.name for row in items if flt(row.total_weight) > 0]
    if not pcs_lines:
        return  # no pcs on this order: ERPNext's figures stand

    delivered = delivered_pcs(pcs_lines)
    billed = billed_pcs(pcs_lines)

    def fraction(done, total):
        return min(max(flt(done) / flt(total), 0), 1) if flt(total) else 0

    qty_total = delivered_total = amount_total = billed_total = 0
    for row in items:
        qty, amount = abs(flt(row.qty)), abs(flt(row.amount))
        qty_total += qty
        amount_total += amount
        if flt(row.total_weight) > 0:
            delivered_total += qty * fraction(delivered.get(row.name, 0), row.total_weight)
            billed_total += amount * fraction(billed.get(row.name, 0), row.total_weight)
        else:
            delivered_total += min(abs(flt(row.delivered_qty)), qty)
            billed_total += min(abs(flt(row.billed_amt)), amount)

    per_delivered = flt(delivered_total / qty_total * 100, 6) if qty_total else 0
    per_billed = flt(billed_total / amount_total * 100, 6) if amount_total else 0
    per_delivered = 100 if per_delivered >= COMPLETE_PERCENTAGE else per_delivered
    per_billed = 100 if per_billed >= COMPLETE_PERCENTAGE else per_billed

    so = frappe.get_doc("Sales Order", so_name)
    values = {"per_delivered": per_delivered, "per_billed": per_billed}
    if so.meta.has_field("delivery_status") and so.delivery_status != "Not Applicable":
        values["delivery_status"] = _status(per_delivered, "Delivered")
    if so.meta.has_field("billing_status") and so.billing_status != "Not Applicable":
        values["billing_status"] = _status(per_billed, "Billed")

    so.db_set(values, update_modified=False)
    so.set_status(update=True)
    if notify:
        so.notify_update()
