// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

frappe.listview_settings["Marketplace Listing"] = {
	get_indicator(doc) {
		const colours = {
			Linked: "green",
			"Needs Colour Mapping": "orange",
			"No Matching Item": "orange",
			"Unknown Style": "red",
			"Not Recognised": "red",
			Conflict: "red",
			Ignored: "gray",
		};
		return [__(doc.match_status), colours[doc.match_status] || "gray", `match_status,=,${doc.match_status}`];
	},
	onload(list) {
		if (!frappe.user.has_role("System Manager")) return;
		list.page.add_inner_button(__("Load Listings"), () =>
			frappe.call("frappe_ecom.item_matching.load_listings_now").then((r) =>
				frappe.show_alert({ message: r.message, indicator: "blue" }, 10)
			)
		);
		list.page.add_inner_button(__("Match Again"), () =>
			frappe
				.call({ method: "frappe_ecom.item_matching.match_now", freeze: true })
				.then((r) => {
					const text = Object.entries(r.message || {})
						.map(([status, count]) => `${count} ${status}`)
						.join(", ");
					frappe.show_alert({ message: __("Matched: {0}", [text]), indicator: "green" }, 10);
					list.refresh();
				})
		);
	},
};
