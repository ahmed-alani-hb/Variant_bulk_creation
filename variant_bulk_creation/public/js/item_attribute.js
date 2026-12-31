// SPDX-License-Identifier: MIT

const VBC_VALUES_TABLE = 'item_attribute_values';
const VBC_COLOR_FIELD = 'hex_color';

/** "#RRGGBB", or null if not a hex color. Mirrors normalise_hex_color in item_attribute.py. */
function vbcNormaliseHexColor(value) {
    const match = /^#?([0-9A-F]{3}|[0-9A-F]{6})$/i.exec((value || '').trim());
    if (!match) return null;
    let digits = match[1];
    if (digits.length === 3) digits = digits.replace(/./g, '$&$&');
    return `#${digits.toUpperCase()}`;
}

/** Show the Color column only for attributes marked "Is Color". */
function vbcToggleColorColumn(frm) {
    const grid = frm.fields_dict[VBC_VALUES_TABLE] && frm.fields_dict[VBC_VALUES_TABLE].grid;
    // Field is missing until the site has been migrated
    if (!grid || !(grid.docfields || []).some((df) => df.fieldname === VBC_COLOR_FIELD)) return;

    const show = !!cint(frm.doc.is_color);
    grid.update_docfield_property(VBC_COLOR_FIELD, 'hidden', show ? 0 : 1);

    const shown = (grid.visible_columns || []).some(([df]) => df.fieldname === VBC_COLOR_FIELD);
    if (shown !== show) {
        // An open picker would be stranded once its cell is rebuilt
        $('.color-picker-popover').remove();
        grid.reset_grid();
    }
}

/** Frappe only styles the color swatch while a cell is being edited. */
function vbcInjectSwatchCss() {
    if (document.getElementById('vbc-swatch-css')) return;
    const style = document.createElement('style');
    style.id = 'vbc-swatch-css';
    style.textContent = `
        [data-fieldname="${VBC_VALUES_TABLE}"] .static-area .selected-color {
            display: inline-block;
            width: 16px;
            height: 16px;
            margin-right: 8px;
            border: 1px solid var(--border-color, #d1d8dd);
            border-radius: 5px;
            vertical-align: middle;
        }
    `;
    document.head.appendChild(style);
}

/**
 * Frappe's color input only understands "#RRGGBB" and silently empties the
 * field for anything else. Tidy up what was typed or pasted before Frappe's
 * own handler sees it, and say so when it is not a hex color.
 */
function vbcTidyTypedColors(frm) {
    const wrapper = frm.fields_dict[VBC_VALUES_TABLE].$wrapper.get(0);
    if (wrapper._vbc_tidy_colors) return;
    wrapper._vbc_tidy_colors = true;

    wrapper.addEventListener('change', (e) => {
        const input = e.target;
        if (!input.matches(`input[data-fieldname="${VBC_COLOR_FIELD}"]`)) return;
        const typed = input.value.trim();
        if (!typed) return;

        const color = vbcNormaliseHexColor(typed);
        if (color) {
            input.value = color;
            return;
        }
        const idx = $(input).closest('.grid-row').attr('data-idx');
        frappe.show_alert({
            message: __('Row {0}: {1} is not a valid hex color. Use a code like #F1F0EA.', [
                idx,
                frappe.utils.escape_html(typed).bold(),
            ]),
            indicator: 'red',
        });
    }, true);
}

frappe.ui.form.on('Item Attribute', {
    refresh(frm) {
        vbcInjectSwatchCss();
        vbcTidyTypedColors(frm);
        vbcToggleColorColumn(frm);
    },

    is_color(frm) {
        vbcToggleColorColumn(frm);
    },
});
