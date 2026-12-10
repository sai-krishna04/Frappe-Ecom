// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

frappe.ui.form.on("Stock Item Group", {
	refresh(frm) {
		const unmapped = frm.doc.unmapped_shopify_colours || frm.doc.unmapped_word_colours;
		if (!unmapped || !frappe.user.has_role("System Manager")) return;
		frm.add_custom_button(__("Suggest Colours"), () =>
			frappe
				.call("frappe_ecom.item_matching.suggest_colours", { style: frm.doc.name })
				.then((r) => {
					const suggestions = r.message || {};
					let filled = 0;
					(frm.doc.colours || []).forEach((row) => {
						for (const field of ["shopify_colour", "word_colour"]) {
							const value = (suggestions[field] || {})[row.colour_code];
							if (!row[field] && value) {
								frappe.model.set_value(row.doctype, row.name, field, value);
								filled++;
							}
						}
					});
					frappe.msgprint(
						filled
							? __("{0} filled in from the colour words. Check them, then save.", [filled])
							: __("No clear suggestion: fill in the Shopify colours by hand.")
					);
				})
		);
	},
});
