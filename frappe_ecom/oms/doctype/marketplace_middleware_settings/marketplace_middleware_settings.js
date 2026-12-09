// Copyright (c) 2026, Sai Krishna and contributors
// For license information, please see license.txt

// Shopify stores are connected through the middleware: the store's owner
// approves the app on Shopify, then confirms on the middleware's page.

frappe.ui.form.on("Marketplace Middleware Settings", {
	refresh(frm) {
		if (frm.is_dirty()) return;
		frm.add_custom_button(__("Connect Shopify Store"), () => connect_shopify(), __("Shopify"));
		frm.add_custom_button(__("Shopify Stores"), () => show_stores(), __("Shopify"));
	},
});

function connect_shopify() {
	frappe.prompt(
		[
			{
				fieldname: "shop",
				fieldtype: "Data",
				label: __("Store address"),
				description: __("The store's myshopify.com address, for example my-store.myshopify.com"),
				reqd: 1,
			},
		],
		({ shop }) =>
			frappe.call({
				method: "frappe_ecom.api.shopify_connect",
				args: { shop },
				freeze: true,
				callback: (r) => {
					const answer = r.message || {};
					if (!answer.authorize_url) return;
					const d = new frappe.ui.Dialog({
						title: __("Approve on Shopify"),
						primary_action_label: __("Open Shopify"),
						primary_action() {
							window.open(answer.authorize_url, "_blank", "noopener");
							d.hide();
							frappe.show_alert(
								{
									message: __(
										"After approving and confirming, use Shopify Stores to check, then Load Sellers in Marketplace Order Sync."
									),
									indicator: "blue",
								},
								15
							);
						},
					});
					d.$body.append(
						$("<p>").text(
							__(
								"Open Shopify within 10 minutes, signed in as the owner of {0}, approve the app, then confirm on the page that follows.",
								[answer.shop]
							)
						)
					);
					d.show();
				},
			}),
		__("Connect a Shopify store"),
		__("Continue")
	);
}

const STATUS_COLOUR = { authorized: "green", pending: "orange", reauthorization_required: "red" };

function show_stores() {
	frappe.call({
		method: "frappe_ecom.api.shopify_status",
		type: "GET",
		freeze: true,
		callback: (r) => {
			const answer = r.message || {};
			const $body = $("<div>");
			const stores = answer.stores || [];
			if (!stores.length) {
				$body.append($("<p>").text(__("No Shopify store is connected.")));
			} else {
				const $table = $(`<table class="table table-bordered table-sm">
					<thead><tr>
						<th>${__("Store")}</th><th>${__("Status")}</th><th>${__("Method")}</th><th>${__("Scopes")}</th>
					</tr></thead><tbody></tbody></table>`);
				for (const store of stores) {
					const colour = STATUS_COLOUR[store.status] || "gray";
					// Built with .text(): values from the middleware are never HTML.
					$("<tr>")
						.append($("<td>").text(store.shop + (store.mock ? " (mock)" : "")))
						.append($("<td>").append($(`<span class="indicator-pill ${colour}">`).text(store.status)))
						.append($("<td>").text(store.method || ""))
						.append($("<td>").text(store.scopes || ""))
						.appendTo($table.find("tbody"));
				}
				$body.append($table);
				if (stores.some((s) => s.status === "reauthorization_required")) {
					$body.append(
						$("<p class='text-muted'>").text(
							__("A store marked reauthorization_required must be connected again (Connect Shopify Store).")
						)
					);
				}
			}
			if (answer.pending_shop) {
				$body.append(
					$("<p class='text-muted'>").text(
						__("Waiting for approval: {0}", [answer.pending_shop])
					)
				);
			}
			frappe.msgprint({ title: __("Shopify stores"), message: $body.html(), wide: true });
		},
	});
}
