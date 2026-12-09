"""order_key gains the seller: "amazon:171-..." becomes
"amazon:A20Z5SWVBVGY72:171-...", so two sellers with the same order number
are two orders."""

import frappe

from frappe_ecom.order_sync import _order_key


def execute():
	for row in frappe.get_all(
		"Marketplace Order",
		fields=["name", "marketplace", "seller_id", "order_id", "marketplace_order_id", "order_key"],
	):
		code = (row.marketplace or "").lower()
		ref = row.marketplace_order_id or row.order_id
		if row.order_key != f"{code}:{ref}":
			continue  # already in the new format
		frappe.db.set_value(
			"Marketplace Order",
			row.name,
			"order_key",
			_order_key(code, row.seller_id, ref),
			update_modified=False,
		)
