// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

frappe.ui.form.on("Marketplace Order", {
	refresh(frm) {
		frm.disable_save();
		if (frm.doc.tracking_url && frm.doc.tracking_url.startsWith("https://")) {
			frm.add_custom_button(__("Track Shipment"), () => window.open(frm.doc.tracking_url, "_blank", "noopener"));
		}
	},
});
