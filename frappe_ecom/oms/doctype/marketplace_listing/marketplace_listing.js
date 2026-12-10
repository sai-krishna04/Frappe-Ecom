// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

frappe.ui.form.on("Marketplace Listing", {
	refresh(frm) {
		if (frm.doc.stock_item || !frappe.user.has_role("System Manager")) return;
		if (["No Matching Item", "Unknown Style", "Not Recognised"].includes(frm.doc.match_status)) {
			frm.add_custom_button(__("Create Item From This Listing"), () =>
				frappe
					.call({
						method: "frappe_ecom.item_matching.create_item_from_listing",
						args: { listing: frm.doc.name },
						freeze: true,
					})
					.then((r) => {
						frappe.show_alert({ message: __("Linked to {0}", [r.message]), indicator: "green" });
						frm.reload_doc();
					})
			);
		}
	},
});
