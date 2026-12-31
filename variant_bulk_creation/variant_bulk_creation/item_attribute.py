# SPDX-License-Identifier: MIT
"""Hex colors on the values of an Item Attribute marked as "Is Color"."""

from __future__ import annotations

import re
from typing import Optional

import frappe
from frappe import _

_HEX_COLOR = re.compile(r"#?([0-9A-F]{3}|[0-9A-F]{6})", re.IGNORECASE)


def normalise_hex_color(value: str) -> Optional[str]:
    """Return value as "#RRGGBB", or None if it is not a hex color.

    The "#" is optional and the short "#RGB" form is expanded. Keep in step
    with vbcNormaliseHexColor in public/js/item_attribute.js.
    """
    match = _HEX_COLOR.fullmatch(str(value).strip())
    if not match:
        return None
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(digit * 2 for digit in digits)
    return f"#{digits.upper()}"


def validate_hex_colors(doc, _event: Optional[str] = None) -> None:
    """Normalise the color of every value; colors are optional.

    Runs whether or not "Is Color" is ticked, because unticking it only hides
    the colors.
    """
    for row in doc.get("item_attribute_values") or []:
        if not row.get("hex_color"):
            continue
        color = normalise_hex_color(row.hex_color)
        if not color:
            frappe.throw(
                _("Row {0}: {1} is not a valid hex color. Use a code like #F1F0EA.").format(
                    row.idx, frappe.bold(frappe.utils.escape_html(str(row.hex_color)))
                )
            )
        row.hex_color = color
