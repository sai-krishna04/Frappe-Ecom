// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

frappe.ui.form.on("Marketplace Order Sync", {
	refresh(frm) {
		const run = (full) =>
			frappe.call({
				method: "oms.order_sync.sync_now",
				args: { full: full ? 1 : 0 },
				freeze: true,
				callback: (r) => r.message && frappe.show_alert({ message: r.message, indicator: "blue" }, 7),
			});
		frm.add_custom_button(__("Sync Now"), () => run(false));
		frm.add_custom_button(__("Re-check Last {0} Days", [frm.doc.recheck_days || 30]), () => run(true));
		frm.add_custom_button(__("Marketplace Orders"), () => frappe.set_route("List", "Marketplace Order"));
	},
});
