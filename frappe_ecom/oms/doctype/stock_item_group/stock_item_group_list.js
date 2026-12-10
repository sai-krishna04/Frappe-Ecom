// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

frappe.listview_settings["Stock Item Group"] = {
	get_indicator(doc) {
		return doc.matching_status === "Complete"
			? [__("Complete"), "green", "matching_status,=,Complete"]
			: [__("Incomplete"), "orange", "matching_status,=,Incomplete"];
	},
	onload(list) {
		if (!frappe.user.has_role("System Manager")) return;
		list.page.add_inner_button(__("Map Colours Automatically"), () =>
			frappe
				.call({ method: "frappe_ecom.item_matching.auto_map_now", freeze: true })
				.then((r) => {
					const styles = Object.keys(r.message || {});
					frappe.msgprint(
						styles.length
							? __("Colours filled in for {0} styles: {1}", [styles.length, styles.join(", ")])
							: __("Nothing more could be filled in without doubt. Map the rest by hand.")
					);
					list.refresh();
				})
		);
	},
};
