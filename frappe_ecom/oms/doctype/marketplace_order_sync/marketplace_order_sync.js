// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

frappe.ui.form.on("Marketplace Order Sync", {
	refresh(frm) {
		const run = (full) =>
			frappe.call({
				method: "frappe_ecom.order_sync.sync_now",
				args: { full: full ? 1 : 0 },
				freeze: true,
				callback: (r) => r.message && frappe.show_alert({ message: r.message, indicator: "blue" }, 7),
			});
		frm.add_custom_button(__("Sync Now"), () => run(false));
		frm.add_custom_button(__("Re-check Last {0} Days", [frm.doc.recheck_days || 30]), () => run(true));
		frm.add_custom_button(__("Import All Past Orders"), () =>
			frappe.confirm(
				__("Fetch and store every order placed since {0}? This runs in the background and can take a while (Amazon allows about one search a minute).", [
					frappe.datetime.str_to_user(frm.doc.import_from_date) || __("the start date"),
				]),
				() =>
					frappe.call({
						method: "frappe_ecom.order_sync.import_now",
						freeze: true,
						callback: (r) => r.message && frappe.show_alert({ message: r.message, indicator: "blue" }, 10),
					})
			)
		);
		frm.add_custom_button(__("Load Sellers"), () =>
			frappe.call({
				method: "frappe_ecom.order_sync.load_sellers",
				freeze: true,
				freeze_message: __("Asking the middleware for the connected seller accounts..."),
				callback: (r) => {
					if (r.message) frappe.msgprint({ title: __("Sellers"), message: r.message, indicator: "blue" });
					frm.reload_doc();
				},
			})
		);
		frm.add_custom_button(__("Marketplace Orders"), () => frappe.set_route("List", "Marketplace Order"));
	},
});
