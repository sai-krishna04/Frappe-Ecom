// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

const STATUS_COLOURS = {
	Pending: "orange",
	Open: "blue",
	"Partially Fulfilled": "yellow",
	Fulfilled: "green",
	Cancelled: "red",
	Returned: "purple",
};

frappe.listview_settings["Marketplace Order"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		return [__(doc.status), STATUS_COLOURS[doc.status] || "gray", `status,=,${doc.status}`];
	},
	onload(listview) {
		listview.page.add_inner_button(__("Sync Settings"), () =>
			frappe.set_route("Form", "Marketplace Order Sync")
		);
	},
};
