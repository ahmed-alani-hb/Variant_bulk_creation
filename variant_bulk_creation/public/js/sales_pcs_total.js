// SPDX-License-Identifier: MIT
// Delivery Note / Sales Invoice: keep the document's Total Pieces equal to
// the sum of the item rows' Total Pieces. Row pcs are free entry: they are
// not calculated from qty or the item's weight, and they do not change qty.
// The server recalculates the same total on validate.

(() => {
    function vbcUpdateTotalPcs(frm) {
        if (frm.doc.docstatus !== 0) return;
        const total = (frm.doc.items || []).reduce((sum, row) => sum + flt(row.total_pcs), 0);
        if (flt(frm.doc.total_pcs) !== total) {
            frm.set_value('total_pcs', total);
        }
    }

    ['Delivery Note', 'Sales Invoice'].forEach((doctype) => {
        frappe.ui.form.on(doctype, {
            items_remove: vbcUpdateTotalPcs,
        });

        frappe.ui.form.on(`${doctype} Item`, {
            total_pcs(frm) {
                vbcUpdateTotalPcs(frm);
            },
        });
    });
})();
