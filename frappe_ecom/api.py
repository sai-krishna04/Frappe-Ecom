"""HTTP endpoints of this app, under /api/method/frappe_ecom.api.<name>."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from frappe_ecom import middleware_client
from frappe_ecom.permissions import ROLE, allowed_sellers, sees_all

# Orders are fetched with the site's own middleware credentials. System
# Managers see everything; a Marketplace Seller User sees only the orders of
# the sellers they are listed on.
ALLOWED_ROLES = ("System Manager", ROLE)


# Each live fetch costs marketplace rate limit shared by the whole site.
LIVE_FETCHES_PER_MINUTE = 20


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=LIVE_FETCHES_PER_MINUTE, seconds=60)
def get_orders(marketplace: str, from_date: str, to_date: str):
	"""Orders from one marketplace between two dates (YYYY-MM-DD, inclusive)."""
	frappe.only_for(ALLOWED_ROLES)
	marketplace = _marketplace(marketplace)
	mine = _my_seller_ids(marketplace)
	result = middleware_client.fetch_orders(marketplace, from_date, to_date)
	if mine is not None:
		answer = result.get("response") or {}
		orders = [o for o in answer.get("orders") or [] if o.get("seller_id") in mine]
		answer["orders"] = orders
		if "count" in answer:
			answer["count"] = len(orders)
	return _for_user(result)


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=LIVE_FETCHES_PER_MINUTE, seconds=60)
def get_order(marketplace: str, order_id: str):
	"""One order from one marketplace, by the marketplace's order ID."""
	frappe.only_for(ALLOWED_ROLES)
	marketplace = _marketplace(marketplace)
	mine = _my_seller_ids(marketplace)
	result = middleware_client.fetch_order(marketplace, order_id)
	if mine is not None:
		answer = result.get("response") or {}
		order = answer.get("order")
		if order and order.get("seller_id") not in mine:
			# Someone else's order looks the same as one that does not exist.
			answer["order"] = None
			if "found" in answer:
				answer["found"] = False
	return _for_user(result)


def _marketplace(marketplace: str) -> str:
	"""amazon, flipkart or shopify; anything else is refused before it is
	used anywhere (or shown back in a message)."""
	from frappe_ecom.order_sync import _code

	return _code(marketplace)


def _for_user(result: dict) -> dict:
	"""The answer for the browser. Only System Managers see the technical
	part (the middleware's address and this site's middleware user ID)."""
	if not sees_all():
		result = {**result, "request": None}
	return result


def _my_seller_ids(marketplace: str) -> set[str] | None:
	"""None for users who see everything; otherwise the seller IDs on this
	marketplace the user may see (refused if there are none)."""
	if sees_all():
		return None
	mine = {s.seller_id for s in allowed_sellers() if s.marketplace.lower() == marketplace}
	if not mine:
		frappe.throw(_("You have no access to any {0} seller.").format(marketplace.title()), frappe.PermissionError)
	return mine
