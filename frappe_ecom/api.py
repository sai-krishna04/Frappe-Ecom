"""HTTP endpoints of this app, under /api/method/frappe_ecom.api.<name>."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import date_diff, getdate

from frappe_ecom import middleware_client
from frappe_ecom.permissions import ROLE, allowed_sellers, sees_all

# Orders are fetched with the site's own middleware credentials. System
# Managers see everything; a Marketplace Seller User sees only the orders of
# the sellers they are listed on.
ALLOWED_ROLES = ("System Manager", ROLE)


# Each live fetch costs marketplace rate limit shared by the whole site.
LIVE_FETCHES_PER_MINUTE = 20

# The Orders page fetches at most this many days at once (both days counted).
MAX_PAGE_DAYS = 30

# The shipment status every marketplace's orders are given in common
# (the middleware's ShipmentState).
SHIPMENT_STATES = (
	"not_shipped",
	"ready_to_ship",
	"in_transit",
	"out_for_delivery",
	"delivered",
	"delivery_failed",
	"return_requested",
	"returning",
	"returned",
	"cancelled",
	"lost",
	"unknown",
)


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=LIVE_FETCHES_PER_MINUTE, seconds=60)
def get_orders(
	marketplace: str,
	from_date: str,
	to_date: str,
	seller: str | None = None,
	status: str | None = None,
):
	"""Orders from one marketplace placed between two dates (YYYY-MM-DD,
	inclusive, at most MAX_PAGE_DAYS days).

	`seller`: a Marketplace Seller, needed when the marketplace has several.
	`status`: only orders in these shipment statuses (comma-separated, e.g.
	"cancelled,returned"), the same words for every marketplace."""
	frappe.only_for(ALLOWED_ROLES)
	marketplace = _marketplace(marketplace)
	_check_page_range(from_date, to_date)
	wanted = _statuses(status)
	mine = _my_seller_ids(marketplace)
	seller_id = _seller_choice(marketplace, seller, mine)
	result = middleware_client.fetch_orders(marketplace, from_date, to_date, seller_id=seller_id)
	if mine is not None or wanted:
		answer = result.get("response") or {}
		orders = [
			o
			for o in answer.get("orders") or []
			if (mine is None or o.get("seller_id") in mine)
			and (not wanted or (o.get("shipment_status") or "unknown") in wanted)
		]
		answer["orders"] = orders
		if "count" in answer:
			answer["count"] = len(orders)
	return _for_user(result)


@frappe.whitelist(methods=["GET"])
def get_fetch_targets() -> list[dict]:
	"""Every seller the user may fetch orders from (for "All marketplaces"):
	[{marketplace: "amazon", seller: "AMAZON-A20...", seller_id}], by
	marketplace."""
	frappe.only_for(ALLOWED_ROLES)
	if sees_all():
		sellers = frappe.get_all(
			"Marketplace Seller",
			fields=["name", "marketplace", "seller_id"],
			order_by="marketplace asc, name asc",
		)
	else:
		sellers = sorted(allowed_sellers(), key=lambda s: (s.marketplace, s.name))
	return [
		{"marketplace": s.marketplace.lower(), "seller": s.name, "seller_id": s.seller_id}
		for s in sellers
		if (s.marketplace or "").lower() in middleware_client.MARKETPLACES
	]


def _check_page_range(from_date, to_date):
	if not from_date or not to_date:
		frappe.throw(_("From Date and To Date are required."))
	from_date, to_date = getdate(from_date), getdate(to_date)
	if from_date > to_date:
		frappe.throw(_("From Date cannot be after To Date."))
	if date_diff(to_date, from_date) + 1 > MAX_PAGE_DAYS:
		frappe.throw(_("Pick at most {0} days.").format(MAX_PAGE_DAYS))


def _statuses(status: str | None) -> set[str]:
	wanted = {s.strip().lower() for s in (status or "").split(",") if s.strip()}
	unknown = wanted - set(SHIPMENT_STATES)
	if unknown:
		frappe.throw(_("Unknown shipment status: {0}").format(", ".join(sorted(unknown))))
	return wanted


@frappe.whitelist(methods=["GET"])
@rate_limit(limit=LIVE_FETCHES_PER_MINUTE, seconds=60)
def get_order(marketplace: str, order_id: str, seller: str | None = None):
	"""One order from one marketplace, by the marketplace's order ID."""
	frappe.only_for(ALLOWED_ROLES)
	marketplace = _marketplace(marketplace)
	mine = _my_seller_ids(marketplace)
	seller_id = _seller_choice(marketplace, seller, mine)
	result = middleware_client.fetch_order(marketplace, order_id, seller_id=seller_id)
	if mine is not None:
		answer = result.get("response") or {}
		order = answer.get("order")
		if order and order.get("seller_id") not in mine:
			# Someone else's order looks the same as one that does not exist.
			answer["order"] = None
			if "found" in answer:
				answer["found"] = False
	return _for_user(result)


def _seller_choice(marketplace: str, seller: str | None, mine: set[str] | None) -> str | None:
	"""The seller ID to ask the middleware for: the chosen Marketplace
	Seller's, else for a user who sees only one seller there, that one's.
	None lets the middleware use the organization's only account."""
	if seller:
		found = frappe.db.get_value("Marketplace Seller", seller, ["marketplace", "seller_id"], as_dict=True)
		if not found or (found.marketplace or "").lower() != marketplace:
			frappe.throw(_("That seller is not on this marketplace."))
		if mine is not None and found.seller_id not in mine:
			frappe.throw(_("You have no access to that seller."), frappe.PermissionError)
		return found.seller_id
	if mine is not None and len(mine) == 1:
		return next(iter(mine))
	return None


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


# ----------------------------------------------------------- Shopify stores
#
# Connecting a store: the middleware returns an address on Shopify where the
# store's owner approves the app; Shopify then sends them back to the
# middleware, which asks them to confirm and stores the tokens. Frappe only
# starts it and shows the result.


@frappe.whitelist(methods=["POST"])
def shopify_connect(shop: str) -> dict:
	"""Start connecting a Shopify store to this site's organization."""
	frappe.only_for("System Manager")
	answer = middleware_client.shopify_connect(shop)
	url = answer.get("authorize_url") or ""
	# Only ever an address on the store itself (or the middleware's local
	# Shopify mock): never send the browser anywhere else.
	shop = answer.get("shop") or ""
	on_store = bool(shop) and url.startswith(f"https://{shop}/")
	local_mock = url.startswith(("http://127.0.0.1", "http://localhost")) and "/mock/shopify/" in url
	if not (on_store or local_mock):
		frappe.throw(_("The middleware returned an unexpected address."))
	return {"shop": answer.get("shop"), "authorize_url": url}


@frappe.whitelist(methods=["GET"])
def shopify_status(shop: str | None = None) -> dict:
	"""The organization's Shopify stores and the state of each."""
	frappe.only_for("System Manager")
	answer = middleware_client.shopify_status(shop)
	keep = ("status", "shop", "seller_id", "method", "mock", "scopes", "access_token_expires_at", "refresh_token_expires_at")
	return {
		"status": answer.get("status"),
		"pending_shop": answer.get("pending_shop") or (answer.get("shop") if answer.get("status") == "pending" else None),
		"stores": [{k: store.get(k) for k in keep} for store in answer.get("stores") or []],
	}
