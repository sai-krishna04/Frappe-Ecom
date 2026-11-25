"""HTTP endpoints of this app, under /api/method/oms.api.<name>."""

import frappe

from oms import middleware_client

# Marketplace orders are fetched with the site's own middleware credentials,
# so only these roles may trigger a fetch.
ALLOWED_ROLES = ("System Manager",)


@frappe.whitelist(methods=["GET"])
def get_orders(marketplace: str, from_date: str, to_date: str):
	"""Orders from one marketplace between two dates (YYYY-MM-DD, inclusive)."""
	frappe.only_for(ALLOWED_ROLES)
	return middleware_client.fetch_orders(marketplace, from_date, to_date)


@frappe.whitelist(methods=["GET"])
def get_order(marketplace: str, order_id: str):
	"""One order from one marketplace, by the marketplace's order ID."""
	frappe.only_for(ALLOWED_ROLES)
	return middleware_client.fetch_order(marketplace, order_id)
