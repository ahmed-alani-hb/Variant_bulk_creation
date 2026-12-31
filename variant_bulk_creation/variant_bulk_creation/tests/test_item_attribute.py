# SPDX-License-Identifier: MIT
"""Run with: bench --site <site> run-tests --module
variant_bulk_creation.variant_bulk_creation.tests.test_item_attribute"""

import unittest

import frappe

from variant_bulk_creation.variant_bulk_creation.item_attribute import (
    get_powder_code_colors,
    normalise_hex_color,
)


class TestNormaliseHexColor(unittest.TestCase):
    def test_accepts_common_ways_of_writing_a_hex_code(self):
        for given in ("#F1F0EA", "#f1f0ea", "f1f0ea", "  F1F0EA "):
            self.assertEqual(normalise_hex_color(given), "#F1F0EA", given)
        self.assertEqual(normalise_hex_color("#fff"), "#FFFFFF")
        self.assertEqual(normalise_hex_color("1a9"), "#11AA99")

    def test_rejects_anything_else(self):
        for given in ("red", "9016", "#12345", "#GGGGGG", "#F1F0EA80", "##F1F0EA", "rgb(1,2,3)"):
            self.assertIsNone(normalise_hex_color(given), given)


class TestItemAttributeHexColor(unittest.TestCase):
    def tearDown(self):
        frappe.db.rollback()

    def make(self, *colors, is_color=1):
        return frappe.get_doc(
            {
                "doctype": "Item Attribute",
                "attribute_name": "_Test VBC Color",
                "is_color": is_color,
                "item_attribute_values": [
                    {"attribute_value": f"RAL {i}", "abbr": f"R{i}", "hex_color": color}
                    for i, color in enumerate(colors, start=1)
                ],
            }
        )

    def saved_colors(self, doc):
        return [d.hex_color for d in frappe.get_doc("Item Attribute", doc.name).item_attribute_values]

    def test_colors_are_saved_normalised_and_may_be_empty(self):
        doc = self.make("f1f0ea", None, "").insert()
        self.assertEqual([c or None for c in self.saved_colors(doc)], ["#F1F0EA", None, None])

    def test_invalid_color_is_rejected_naming_the_row(self):
        with self.assertRaisesRegex(frappe.ValidationError, "Row 2.*red"):
            self.make("#F1F0EA", "red").insert()

    def test_unticking_is_color_keeps_the_colors(self):
        doc = self.make("#F1F0EA").insert()
        doc.is_color = 0
        doc.save()
        self.assertEqual(self.saved_colors(doc), ["#F1F0EA"])

    def test_numeric_attribute_still_saves(self):
        frappe.get_doc(
            {
                "doctype": "Item Attribute",
                "attribute_name": "_Test VBC Length",
                "numeric_values": 1,
                "from_range": 1,
                "to_range": 6,
                "increment": 1,
            }
        ).insert()


class TestPowderCodeColors(unittest.TestCase):
    def tearDown(self):
        frappe.db.rollback()

    def make_template(self, name, attribute, colors, is_color=1):
        frappe.get_doc(
            {
                "doctype": "Item Attribute",
                "attribute_name": attribute,
                "is_color": is_color,
                "item_attribute_values": [
                    {"attribute_value": value, "abbr": value, "hex_color": color}
                    for value, color in colors.items()
                ],
            }
        ).insert()
        return frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": name,
                "item_group": "All Item Groups",
                "stock_uom": "Nos",
                "has_variants": 1,
                "attributes": [{"attribute": attribute}],
            }
        ).insert().name

    def test_colors_are_returned_per_template(self):
        a = self.make_template("_VBC A", "_VBC Powder A", {"_vbc1": "#112233", "_vbc2": None})
        b = self.make_template("_VBC B", "_VBC Powder B", {"_vbc3": "#445566"})
        self.assertEqual(
            get_powder_code_colors(frappe.as_json([a, b, "_VBC missing"])),
            {a: {"_vbc1": "#112233"}, b: {"_vbc3": "#445566"}, "_VBC missing": {}},
        )

    def test_ignores_attributes_that_are_not_powder_or_not_a_color(self):
        a = self.make_template("_VBC A", "_VBC Powder A", {"_vbc1": "#112233"}, is_color=0)
        b = self.make_template("_VBC B", "_VBC Trim", {"_vbc3": "#445566"})
        self.assertEqual(get_powder_code_colors([a, b]), {a: {}, b: {}})

    def test_no_templates(self):
        self.assertEqual(get_powder_code_colors("[]"), {})
