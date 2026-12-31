// SPDX-License-Identifier: MIT

const VBC_FETCH_TEMPLATE_METHOD =
    'variant_bulk_creation.variant_bulk_creation.doctype.variant_creation_tool.variant_creation_tool.fetch_template_details';
const VBC_RESOLVE_VARIANT_METHOD =
    'variant_bulk_creation.variant_bulk_creation.sales_order.resolve_sales_order_variant';
const VBC_ATTRIBUTE_QUERY =
    'variant_bulk_creation.variant_bulk_creation.doctype.variant_creation_tool.variant_creation_tool.search_attribute_values';

/* ---------- persistent total-pcs store ---------- */

/**
 * Store user-entered total_pcs values at form level so they survive
 * ERPNext's calculate_taxes_and_totals() which recalculates total_weight
 * for ALL rows (causing floating-point drift like 10 → 9.975).
 */
function vbcEnsurePcsStore(frm) {
    if (!frm._vbc_pcs_store) frm._vbc_pcs_store = {};
}

function vbcStorePcs(frm, cdn, value) {
    vbcEnsurePcsStore(frm);
    frm._vbc_pcs_store[cdn] = value;
}

function vbcGetStoredPcs(frm, cdn) {
    vbcEnsurePcsStore(frm);
    return frm._vbc_pcs_store[cdn];
}

/**
 * Restore all stored total_pcs values after ERPNext recalculation.
 * Called after calculate_taxes_and_totals overwrites total_weight.
 */
function vbcRestoreAllPcs(frm) {
    vbcEnsurePcsStore(frm);
    let net_weight_sum = 0;
    let any_restored = false;

    (frm.doc.items || []).forEach((row) => {
        const stored = frm._vbc_pcs_store[row.name];
        if (stored != null && row.total_weight !== stored) {
            row.total_weight = stored;
            any_restored = true;
        }
        net_weight_sum += flt(row.total_weight);
    });

    if (any_restored) {
        frm.doc.total_net_weight = net_weight_sum;
        frm.refresh_fields();
    }
}

/**
 * Monkey-patch calculate_taxes_and_totals so we can restore pcs
 * values after ERPNext finishes its recalculation.
 */
function vbcPatchCalculation(frm) {
    if (frm._vbc_calc_patched) return;
    frm._vbc_calc_patched = true;

    const orig = frm.cscript.calculate_taxes_and_totals;
    frm.cscript.calculate_taxes_and_totals = function() {
        if (orig) orig.apply(this, arguments);
        vbcRestoreAllPcs(frm);
    };
}

/**
 * On form load/refresh, initialise the pcs store from existing
 * total_weight values (which were saved correctly by before_save hook).
 */
function vbcInitPcsStoreFromDoc(frm) {
    vbcEnsurePcsStore(frm);
    (frm.doc.items || []).forEach((row) => {
        if (row.total_weight && !frm._vbc_pcs_store[row.name]) {
            frm._vbc_pcs_store[row.name] = row.total_weight;
        }
    });
}

function vbcEnsureTemplateCache(frm) {
    frm._vbc_template_cache = frm._vbc_template_cache || {};
}

function vbcCacheTemplateAttributes(frm, template, attributes) {
    vbcEnsureTemplateCache(frm);
    frm._vbc_template_cache[template] = attributes;
}

function vbcGetTemplateAttributes(frm, template) {
    vbcEnsureTemplateCache(frm);
    return frm._vbc_template_cache[template] || null;
}

function vbcFetchAndCacheAttributes(frm, template, { silent = false } = {}) {
    if (!template) {
        return Promise.resolve(null);
    }

    const cached = vbcGetTemplateAttributes(frm, template);
    if (cached) {
        return Promise.resolve(cached);
    }

    return frappe.call({
        method: VBC_FETCH_TEMPLATE_METHOD,
        args: { template_item: template },
        freeze: false,
        silent,
    }).then((response) => {
        const attrs = (response && response.message && response.message.attributes) || [];
        vbcCacheTemplateAttributes(frm, template, attrs);
        return attrs;
    });
}

/**
 * The powder_code / sticker queries read the template's attributes from the
 * cache, so fill it for the templates already on the rows of a loaded order.
 * Templates the server rejects are skipped without a message: the user has
 * not touched them, and their lists simply stay empty.
 */
function vbcCacheRowTemplates(frm) {
    const templates = new Set(
        (frm.doc.items || []).map((row) => row.template_item).filter(Boolean)
    );
    templates.forEach((template) => {
        vbcFetchAndCacheAttributes(frm, template, { silent: true }).catch(() => null);
    });
}

/* ---------- attribute → field mapping ---------- */

function vbcMatchFieldForAttribute(attribute) {
    if (!attribute || !attribute.name) {
        return null;
    }
    const name = attribute.name.toLowerCase();
    if (name.includes('powder')) return 'powder_code';
    if (name.includes('sticker')) return 'sticker';
    if (name.includes('length')) return 'length';
    return null;
}

/* ---------- grid column visibility ---------- */

function vbcSetupGridColumns(frm) {
    const visible_fields = [
        'template_item', 'item_code', 'qty', 'uom',
        'total_weight', 'rate', 'net_amount',
        'sticker', 'length', 'powder_code'
    ];

    const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
    if (!grid) return;

    visible_fields.forEach((fieldname) => {
        grid.update_docfield_property(fieldname, 'in_list_view', 1);
    });

    grid.refresh();
}

/* ---------- variant resolution ---------- */

function vbcClearVariantFields(cdt, cdn) {
    frappe.model.set_value(cdt, cdn, {
        item_code: null,
        item_name: null,
        description: null,
        uom: null,
    });
}

function vbcApplyVariantDetails(frm, cdt, cdn, data) {
    const row = locals[cdt][cdn];

    // Remember pieces-per-kg of the resolved variant, tied to its item_code,
    // so it can never be applied to a different item later. Used only until
    // ERPNext has fetched weight_per_unit onto the row.
    if (row && data.weight_per_piece) {
        row._vbc_variant_ppu = {
            item_code: data.item_code,
            value: 1 / data.weight_per_piece,
        };
    }

    // Set item_code — ERPNext will fetch item details including
    // weight_per_unit (which is set on the variant Item itself)
    const updates = {
        item_code: data.item_code,
        item_name: data.item_name,
        description: data.description,
    };
    if (data.stock_uom) {
        updates.uom = data.stock_uom;
        updates.stock_uom = data.stock_uom;
    }
    if (!frappe.model.get_value(cdt, cdn, 'conversion_factor')) {
        updates.conversion_factor = data.conversion_factor || 1;
    }

    frappe.model.set_value(cdt, cdn, updates);
}

/* ---------- pcs <-> qty calculation ---------- */

/*
 * total_weight on Sales Order Item holds "total pcs".
 * weight_per_unit on the row is pieces per kg (stock UOM).
 *
 *   qty = pcs / (conversion_factor * weight_per_unit)
 *
 * Entering pcs calculates qty. If the user then edits qty by hand, the row
 * switches to "manual qty": pcs and qty keep their own values (a manual
 * ratio), the cells are greyed out, and nothing recalculates qty until the
 * user clicks "Recalculate Qty from Pcs". The flag is saved in manual_qty so
 * the server respects it too.
 */

function vbcPiecesPerStockUnit(row) {
    if (flt(row.weight_per_unit) > 0) {
        return flt(row.weight_per_unit);
    }
    const cached = row._vbc_variant_ppu;
    if (cached && cached.item_code === row.item_code && cached.value > 0) {
        return cached.value;
    }
    return 0;
}

function vbcConversionFactor(row) {
    return flt(row.conversion_factor) || 1;
}

/* Programmatic sets record the value they write, so the field's own
   event handler can tell them apart from user input and skip them. */
function vbcSetQtyQuietly(cdt, cdn, qty) {
    const row = locals[cdt][cdn];
    if (!row) return Promise.resolve();
    row._vbc_expected_qty = qty;
    return frappe.model.set_value(cdt, cdn, 'qty', qty);
}

function vbcSetPcsQuietly(cdt, cdn, pcs) {
    const row = locals[cdt][cdn];
    if (!row) return Promise.resolve();
    row._vbc_expected_pcs = pcs;
    return frappe.model.set_value(cdt, cdn, 'total_weight', pcs);
}

function vbcIsOwnChange(row, key, value) {
    const expected = row[key];
    row[key] = null;
    return expected != null && flt(expected) === flt(value);
}

/* After ERPNext's async recalculations settle, put the exact pcs back. */
function vbcRestoreAfterAjax(frm) {
    frappe.after_ajax(() => vbcRestoreAllPcs(frm));
}

/* ---------- manual qty mode ---------- */

function vbcIsManual(row) {
    return !!(row && cint(row.manual_qty));
}

function vbcSetManual(frm, cdt, cdn, manual) {
    const row = locals[cdt][cdn];
    if (!row || vbcIsManual(row) === manual) return Promise.resolve();
    return frappe.model.set_value(cdt, cdn, 'manual_qty', manual ? 1 : 0)
        .then(() => vbcApplyManualStyles(frm));
}

function vbcInjectManualCss() {
    if (document.getElementById('vbc-manual-qty-css')) return;
    const style = document.createElement('style');
    style.id = 'vbc-manual-qty-css';
    style.textContent = `
        .vbc-manual-qty [data-fieldname="qty"],
        .vbc-manual-qty [data-fieldname="total_weight"] {
            background-color: var(--gray-100, #f3f3f3) !important;
            color: var(--gray-600, #7c7c7c) !important;
        }
        .vbc-manual-qty [data-fieldname="qty"] input,
        .vbc-manual-qty [data-fieldname="total_weight"] input {
            background-color: var(--gray-100, #f3f3f3) !important;
            color: var(--gray-600, #7c7c7c) !important;
        }
    `;
    document.head.appendChild(style);
}

/** Grey out qty / pcs cells of manual rows and toggle the grid button. */
function vbcApplyManualStyles(frm) {
    const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
    if (!grid) return;
    vbcInjectManualCss();

    let any_manual = false;
    (grid.grid_rows || []).forEach((grid_row) => {
        const manual = vbcIsManual(grid_row.doc);
        any_manual = any_manual || manual;
        const $wrapper = grid_row.wrapper || grid_row.row;
        if (!$wrapper) return;
        $wrapper.toggleClass('vbc-manual-qty', manual);
        $wrapper.attr('title', manual
            ? __('Manual Qty: Qty was edited by hand and is not calculated from Pcs.')
            : null);
    });

    vbcToggleGridRecalcButton(frm, any_manual && frm.doc.docstatus === 0);
}

function vbcToggleGridRecalcButton(frm, show) {
    const grid = frm.fields_dict.items.grid;
    const label = __('Recalculate Qty from Pcs');

    if (show && !frm._vbc_recalc_btn && grid.add_custom_button) {
        frm._vbc_recalc_btn = grid.add_custom_button(label, () => {
            const selected = grid.get_selected_children ? grid.get_selected_children() : [];
            const rows = (selected.length ? selected : frm.doc.items || []).filter(vbcIsManual);
            rows.forEach((row) => vbcRecalculateQty(frm, row.doctype, row.name));
        });
    }
    if (frm._vbc_recalc_btn) {
        frm._vbc_recalc_btn.toggle(!!show);
    }
}

/** Re-apply styles whenever the items grid re-renders. */
function vbcPatchGridRefresh(frm) {
    const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
    if (!grid || grid._vbc_refresh_patched) return;
    grid._vbc_refresh_patched = true;
    const orig = grid.refresh;
    grid.refresh = function() {
        const out = orig.apply(this, arguments);
        vbcApplyManualStyles(frm);
        return out;
    };
}

/* ---------- recalculation ---------- */

function vbcRecalcQtyFromPcs(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row || vbcIsManual(row)) return false;

    const pcs = flt(vbcGetStoredPcs(frm, cdn));
    if (!pcs) return false;

    const ppu = vbcPiecesPerStockUnit(row);
    if (!ppu) return false;

    const qty = flt(pcs / (ppu * vbcConversionFactor(row)), precision('qty', row));
    vbcSetQtyQuietly(cdt, cdn, qty).then(() => vbcRestoreAfterAjax(frm));
    return true;
}

/** "Recalculate Qty from Pcs": leave manual mode and calculate qty again. */
function vbcRecalculateQty(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row) return;

    if (!flt(vbcGetStoredPcs(frm, cdn)) && flt(row.total_weight)) {
        vbcStorePcs(frm, cdn, row.total_weight);
    }

    vbcSetManual(frm, cdt, cdn, false).then(() => {
        if (!vbcRecalcQtyFromPcs(frm, cdt, cdn)) {
            frappe.show_alert({
                message: __('Row {0}: enter Pcs and make sure the item has a weight configured.', [row.idx]),
                indicator: 'orange',
            });
        }
    });
}

function vbcOnPcsChanged(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row) return;
    if (vbcIsOwnChange(row, '_vbc_expected_pcs', row.total_weight)) return;

    const pcs = flt(row.total_weight);
    vbcStorePcs(frm, cdn, pcs);

    if (!pcs) {
        // Pcs cleared: clear qty too and leave manual mode.
        vbcSetManual(frm, cdt, cdn, false);
        vbcSetQtyQuietly(cdt, cdn, 0).then(() => vbcRestoreAfterAjax(frm));
        return;
    }

    // Manual ratio: keep the hand-entered qty.
    if (vbcIsManual(row)) {
        vbcRestoreAfterAjax(frm);
        return;
    }

    if (!vbcPiecesPerStockUnit(row)) {
        frappe.show_alert({
            message: __('Row {0}: item has no weight configured, Qty cannot be calculated from Pcs.', [row.idx]),
            indicator: 'orange',
        });
        return;
    }

    vbcRecalcQtyFromPcs(frm, cdt, cdn);
}

function vbcOnQtyChanged(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row) return;
    if (vbcIsOwnChange(row, '_vbc_expected_qty', row.qty)) return;

    // Qty typed by hand after pcs was entered: keep both as entered.
    if (flt(vbcGetStoredPcs(frm, cdn))) {
        vbcSetManual(frm, cdt, cdn, true);
        vbcRestoreAfterAjax(frm);
    }
}

function vbcClearQtyAndPcs(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row) return;
    vbcStorePcs(frm, cdn, 0);
    vbcSetManual(frm, cdt, cdn, false);
    vbcSetPcsQuietly(cdt, cdn, 0);
    vbcSetQtyQuietly(cdt, cdn, 0);
}

/**
 * Item changed: clear qty and pcs so the user re-enters them for the new item.
 * ERPNext fetches item details asynchronously and sets qty (to 1) when they
 * arrive, so clear again once those requests have settled.
 */
function vbcResetOnItemChange(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row) return;

    const token = (row._vbc_reset_token || 0) + 1;
    row._vbc_reset_token = token;

    vbcClearQtyAndPcs(frm, cdt, cdn);

    frappe.after_ajax(() => {
        setTimeout(() => {
            frappe.after_ajax(() => {
                const r = locals[cdt] && locals[cdt][cdn];
                if (r && r._vbc_reset_token === token) {
                    vbcClearQtyAndPcs(frm, cdt, cdn);
                    vbcRestoreAfterAjax(frm);
                }
            });
        }, 100);
    });
}

function vbcMaybeResolveVariant(frm, cdt, cdn) {
    const row = locals[cdt][cdn];
    if (!row) return;

    const template = row.template_item;
    if (!template) return;

    if (!row.powder_code || row.length == null || !row.sticker) {
        return;
    }

    vbcFetchAndCacheAttributes(frm, template).then(() => {
        frappe.call({
            method: VBC_RESOLVE_VARIANT_METHOD,
            args: {
                template_item: template,
                powder_code: row.powder_code,
                length: row.length,
                sticker: row.sticker,
            },
            freeze: false,
        }).then((response) => {
            if (response && response.message) {
                vbcApplyVariantDetails(frm, cdt, cdn, response.message);
            }
        });
    });
}

/* ---------- Sales Order form events ---------- */

frappe.ui.form.on('Sales Order', {
    setup(frm) {
        vbcPatchCalculation(frm);

        frm.set_query('template_item', 'items', () => ({
            filters: {
                has_variants: 1,
                variant_of: ['=', ''],
            },
        }));

        // Powder code and sticker: ALWAYS use custom query to avoid
        // Frappe's standard link query which fails on child doctypes
        // ("Item Attribute Value is not a valid parent DocType")
        ['powder_code', 'sticker'].forEach((fieldname) => {
            frm.set_query(fieldname, 'items', (doc, cdt, cdn) => {
                const row = locals[cdt][cdn];
                if (!row || !row.template_item) {
                    // Return impossible filter to prevent standard query
                    return { filters: { name: 'NONE' } };
                }

                const attributes = vbcGetTemplateAttributes(frm, row.template_item);
                if (!attributes || !attributes.length) {
                    return { filters: { name: 'NONE' } };
                }

                const attr = attributes.find((a) => vbcMatchFieldForAttribute(a) === fieldname);
                if (!attr) {
                    return { filters: { name: 'NONE' } };
                }

                return {
                    query: VBC_ATTRIBUTE_QUERY,
                    filters: { attribute: attr.name },
                };
            });
        });
    },

    refresh(frm) {
        vbcPatchGridRefresh(frm);
        vbcSetupGridColumns(frm);
        vbcInitPcsStoreFromDoc(frm);
        vbcCacheRowTemplates(frm);
        vbcPatchCalculation(frm);
        vbcApplyManualStyles(frm);
    },
});

/* ---------- Sales Order Item events ---------- */

frappe.ui.form.on('Sales Order Item', {
    template_item(frm, cdt, cdn) {
        const row = locals[cdt][cdn] || {};

        frappe.model.set_value(cdt, cdn, {
            powder_code: null,
            sticker: null,
            length: null,
        });
        vbcClearVariantFields(cdt, cdn);

        if (!row.template_item) return;

        vbcFetchAndCacheAttributes(frm, row.template_item);
    },

    powder_code(frm, cdt, cdn) {
        const row = locals[cdt][cdn] || {};
        if (!row.powder_code) {
            vbcClearVariantFields(cdt, cdn);
            return;
        }
        vbcMaybeResolveVariant(frm, cdt, cdn);
    },

    length(frm, cdt, cdn) {
        const row = locals[cdt][cdn] || {};
        if (row.length == null) {
            vbcClearVariantFields(cdt, cdn);
            return;
        }
        vbcMaybeResolveVariant(frm, cdt, cdn);
    },

    sticker(frm, cdt, cdn) {
        const row = locals[cdt][cdn] || {};
        if (!row.sticker) {
            vbcClearVariantFields(cdt, cdn);
            return;
        }
        vbcMaybeResolveVariant(frm, cdt, cdn);
    },

    item_code(frm, cdt, cdn) {
        vbcResetOnItemChange(frm, cdt, cdn);
    },

    total_weight(frm, cdt, cdn) {
        vbcOnPcsChanged(frm, cdt, cdn);
    },

    qty(frm, cdt, cdn) {
        vbcOnQtyChanged(frm, cdt, cdn);
    },

    // UOM change makes ERPNext fetch and set a new conversion_factor,
    // which lands here as well. Skipped for manual-qty rows.
    conversion_factor(frm, cdt, cdn) {
        vbcRecalcQtyFromPcs(frm, cdt, cdn);
    },

    recalculate_qty(frm, cdt, cdn) {
        vbcRecalculateQty(frm, cdt, cdn);
    },
});
