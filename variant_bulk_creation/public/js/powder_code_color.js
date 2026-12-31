// SPDX-License-Identifier: MIT

/* Fills the Powder Code cell of each Sales Order line with its color. */

const VBC_POWDER_COLORS_METHOD =
    'variant_bulk_creation.variant_bulk_creation.item_attribute.get_powder_code_colors';

/** Black or white, whichever has the higher WCAG contrast on the color. */
function vbcReadableTextColor(hex) {
    const [r, g, b] = [1, 3, 5].map((i) => {
        const channel = parseInt(hex.slice(i, i + 2), 16) / 255;
        return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
    });
    const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    // Contrast with black and with white is equal at 0.179
    return luminance > 0.179 ? '#000000' : '#FFFFFF';
}

function vbcPowderColorRule(row_name, hex) {
    const row = `.grid-row[data-name="${CSS.escape(row_name)}"]`;
    const cell = `${row} .grid-static-col[data-fieldname="powder_code"]`;
    const input = `${row} input[data-fieldname="powder_code"]`;
    const read_only = `${row} .frappe-control[data-fieldname="powder_code"] .control-value`;
    return `
        ${cell}, ${input}, ${read_only} { background-color: ${hex} !important; }
        ${cell} .static-area, ${cell} .static-area *,
        ${input}, ${read_only}, ${read_only} * {
            color: ${vbcReadableTextColor(hex)} !important;
        }
    `;
}

/**
 * Written as style rules keyed by row name, rather than set on the cells, so
 * the colors survive the grid redrawing its cells.
 */
function vbcApplyPowderColors(frm) {
    let style = document.getElementById('vbc-powder-colors');
    if (!style) {
        style = document.createElement('style');
        style.id = 'vbc-powder-colors';
        document.head.appendChild(style);
    }
    const colors = frm._vbc_powder_colors || {};
    style.textContent = (frm.doc.items || [])
        .map((row) => {
            const hex = (colors[row.template_item] || {})[row.powder_code];
            return /^#[0-9A-F]{6}$/i.test(hex || '') ? vbcPowderColorRule(row.name, hex) : '';
        })
        .join('');
}

/** Fetch the colors of all templates on the order, then apply them. */
function vbcLoadPowderColors(frm) {
    vbcApplyPowderColors(frm);
    const templates = [
        ...new Set((frm.doc.items || []).map((row) => row.template_item).filter(Boolean)),
    ];
    if (!templates.length) return;

    frappe
        .call({ method: VBC_POWDER_COLORS_METHOD, args: { template_items: templates } })
        .then((response) => {
            frm._vbc_powder_colors = Object.assign(
                frm._vbc_powder_colors || {},
                response && response.message
            );
            vbcApplyPowderColors(frm);
        });
}

frappe.ui.form.on('Sales Order', {
    refresh: vbcLoadPowderColors,
});

frappe.ui.form.on('Sales Order Item', {
    template_item: vbcLoadPowderColors,
    powder_code: vbcApplyPowderColors,
    items_add: vbcApplyPowderColors,
});
