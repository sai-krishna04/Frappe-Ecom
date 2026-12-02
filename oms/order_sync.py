"""Background order sync: fetch orders from the marketplaces through the
middleware and keep one Marketplace Order per order.

    every 15 minutes  sync_recent()   orders placed in the last `recent_days`
    once a day        sync_recheck()  orders placed in the last `recheck_days`,
                                      to catch later changes (shipped,
                                      delivered, cancelled, returned)
    on request        sync_now()      the "Sync Now" buttons

Each marketplace syncs in its own background job, and a marketplace whose job
is still queued or running is not queued again, so two syncs of the same
marketplace never overlap.

No order is stored twice: each order has a unique `order_key`
(marketplace:internal ID) and a unique name (AMAZON-408-..., SHOPIFY-1001).
An order already stored is only saved again when something in it changed,
and every such save is kept in the order's version history (status
pending -> shipped -> delivered ...).
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import add_days, convert_utc_to_system_timezone, flt, get_datetime, getdate, now_datetime, today

from oms import middleware_client

SETTINGS = "Marketplace Order Sync"
ORDER = "Marketplace Order"
CHANNEL = "Marketplace Sync Channel"
# The middleware's code -> the label stored in Marketplace Order.
MARKETPLACES = {"amazon": "Amazon", "flipkart": "Flipkart", "shopify": "Shopify"}
# One middleware request covers at most this many days, so a long re-check
# stays well inside the request timeout.
WINDOW_DAYS = 7
STATUSES = {
	"pending": "Pending",
	"open": "Open",
	"partially_fulfilled": "Partially Fulfilled",
	"fulfilled": "Fulfilled",
	"cancelled": "Cancelled",
	"returned": "Returned",
}


# ---------------------------------------------------------------- scheduling


def sync_recent():
	"""Scheduler, every 15 minutes."""
	_enqueue_all(full=False)


def sync_recheck():
	"""Scheduler, daily."""
	_enqueue_all(full=True)


@frappe.whitelist()
def sync_now(marketplace: str | None = None, full: int | str = 0):
	"""The "Sync Now" / "Re-check Now" buttons. Queues the sync and returns."""
	frappe.only_for("System Manager")
	full = bool(int(full or 0))
	codes = [_code(marketplace)] if marketplace else _enabled_codes()
	if not codes:
		frappe.throw(_("No marketplace is enabled in {0}.").format(SETTINGS))
	queued = [code for code in codes if _enqueue(code, full)]
	if not queued:
		return _("A sync is already running for these marketplaces.")
	names = ", ".join(MARKETPLACES[code] for code in queued)
	return _("Sync queued for {0}. Refresh in a minute to see the result.").format(names)


def _enqueue_all(full: bool):
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enable_sync:
		return
	for code in _enabled_codes():
		_enqueue(code, full)


def _enabled_codes() -> list[str]:
	settings = frappe.get_doc(SETTINGS)
	settings.add_missing_channels()
	return [_code(row.marketplace) for row in settings.channels if row.enabled]


def _enqueue(code: str, full: bool) -> bool:
	"""Queue one marketplace's sync unless one is already queued or running."""
	job_id = f"oms-order-sync-{code}"
	if frappe.utils.background_jobs.is_job_enqueued(job_id):
		return False
	frappe.enqueue(
		"oms.order_sync.sync_marketplace",
		queue="long",
		timeout=1800,
		job_id=job_id,
		deduplicate=True,
		marketplace=code,
		full=full,
	)
	return True


def _code(marketplace: str | None) -> str:
	code = (marketplace or "").strip().lower()
	if code not in MARKETPLACES:
		frappe.throw(_("Marketplace must be one of: {0}").format(", ".join(MARKETPLACES.values())))
	return code


# ---------------------------------------------------------------- the sync


def sync_marketplace(marketplace: str, full: bool = False) -> dict:
	"""Fetch one marketplace's orders and store them. Returns the counts."""
	code = _code(marketplace)
	settings = frappe.get_doc(SETTINGS)
	days = settings.recheck_days if full else settings.recent_days
	days = min(max(int(days or 1), 1), 60)

	counts = {"fetched": 0, "created": 0, "updated": 0, "unchanged": 0, "failed": 0}
	started = now_datetime()
	error, status = None, "Success"
	first_day = getdate(add_days(today(), -(days - 1)))
	last_day = getdate(today())

	window_start = first_day
	while window_start <= last_day:
		window_end = min(getdate(add_days(window_start, WINDOW_DAYS - 1)), last_day)
		try:
			answer = middleware_client.fetch_orders(code, window_start, window_end, view="full")["response"]
		except Exception as exc:
			frappe.db.rollback()
			error = _plain(exc)
			status = "Not Connected" if "not connected" in error.lower() else "Failed"
			break
		orders = answer.get("orders") or []
		counts["fetched"] += len(orders)
		for order in orders:
			try:
				counts[store_order(order)] += 1
				frappe.db.commit()
			except Exception:
				frappe.db.rollback()
				counts["failed"] += 1
				frappe.log_error(
					title=f"Order sync: could not store a {MARKETPLACES[code]} order",
					message=frappe.get_traceback(),
				)
		if answer.get("complete") is False:
			error = _("The marketplace returned only part of the orders for {0} to {1}.").format(
				window_start, window_end
			)
		window_start = getdate(add_days(window_end, 1))

	if status == "Success" and counts["failed"]:
		status = "Failed"
		error = error or _("{0} order(s) could not be stored; see Error Log.").format(counts["failed"])
	_record_result(code, full, started, status, counts, error)
	return counts


def _record_result(code, full, started, status, counts, error):
	"""Write the result on the marketplace's row in Marketplace Order Sync.

	Written straight to the row, so syncs of different marketplaces running at
	the same time do not overwrite each other's results."""
	settings = frappe.get_doc(SETTINGS)
	row = next((r for r in settings.channels if r.marketplace == MARKETPLACES[code]), None)
	if row is None or row.is_new():
		settings.add_missing_channels()
		settings.save(ignore_permissions=True)
		row = next(r for r in settings.channels if r.marketplace == MARKETPLACES[code])
	result = _("{fetched} fetched: {created} new, {updated} updated, {unchanged} unchanged").format(**counts)
	if counts["failed"]:
		result += _(", {0} failed").format(counts["failed"])
	values = {
		"last_sync_at": started,
		"last_status": status,
		"last_result": result if status != "Not Connected" else _("Not connected in the middleware."),
		"last_error": error,
	}
	if full:
		values["last_full_sync_at"] = started
	frappe.db.set_value(CHANNEL, row.name, values, update_modified=False)
	frappe.db.commit()


def _plain(exc: Exception) -> str:
	return frappe.utils.strip_html(str(exc)) or type(exc).__name__


# ---------------------------------------------------------------- one order


def store_order(order: dict) -> str:
	"""Create or update the Marketplace Order for one common-format order.

	Returns "created", "updated" or "unchanged"."""
	values, items = order_values(order)
	values["sync_hash"] = _fingerprint(order)
	name = frappe.db.get_value(ORDER, {"order_key": values["order_key"]}, ["name", "sync_hash"], as_dict=True)

	if name and name.sync_hash == values["sync_hash"]:
		return "unchanged"
	if not name:
		doc = frappe.new_doc(ORDER)
		doc.update(values)
		doc.set("items", items)
		doc.last_synced_at = now_datetime()
		try:
			doc.insert(ignore_permissions=True)
			return "created"
		except frappe.DuplicateEntryError:
			# Stored by another job a moment ago: update it instead.
			frappe.db.rollback()
			name = frappe.db.get_value(ORDER, {"order_key": values["order_key"]}, ["name"], as_dict=True)
			if not name:
				raise

	doc = frappe.get_doc(ORDER, name.name)
	doc.update(values)
	doc.set("items", items)
	doc.last_synced_at = now_datetime()
	doc.save(ignore_permissions=True)
	return "updated"


def order_values(order: dict) -> tuple[dict, list[dict]]:
	"""The Marketplace Order fields and item rows for one common-format order."""
	code = _code(order.get("marketplace"))
	order_id = str(order.get("order_id") or "").strip()
	if not order_id:
		raise ValueError("an order without an order_id")
	internal_id = order.get("marketplace_order_id") or None
	currency = order.get("currency")
	ship_to = order.get("ship_to") or {}
	address = order.get("shipping_address") or {}
	fulfillment = order.get("fulfillment") or {}
	shipment = _latest_shipment(order.get("shipments") or [])

	values = {
		"marketplace": MARKETPLACES[code],
		"order_id": order_id,
		"marketplace_order_id": internal_id,
		# Shopify's internal ID never changes; elsewhere the order ID is the ID.
		"order_key": f"{code}:{internal_id or order_id}",
		"test_order": 1 if order.get("test") else 0,
		"status": STATUSES.get(order.get("status"), "Open"),
		"marketplace_status": order.get("marketplace_status"),
		"fulfillment_status": order.get("fulfillment_status"),
		"ordered_at": _when(order.get("ordered_at")),
		"marketplace_updated_at": _when(order.get("updated_at")),
		"cancelled_at": _when(order.get("cancelled_at")),
		"cancel_reason": order.get("cancel_reason"),
		"customer_name": order.get("customer") or address.get("name"),
		"phone": order.get("phone") or address.get("phone"),
		"email": order.get("email"),
		"ship_to_city": ship_to.get("city") or address.get("city"),
		"ship_to_state": ship_to.get("state") or address.get("state"),
		"ship_to_pincode": ship_to.get("postal_code") or address.get("postal_code"),
		"ship_to_country": ship_to.get("country") or address.get("country"),
		"shipping_address": _address_text(address),
		"payment_method": order.get("payment_method"),
		"payment_status": order.get("payment_status"),
		"currency": currency,
		"subtotal": flt(order.get("subtotal")),
		"discount": flt(order.get("discount")),
		"shipping_amount": flt(order.get("shipping")),
		"tax": flt(order.get("tax")),
		"total": flt(order.get("total")),
		"refunded": flt(order.get("refunded")),
		"fulfillment_channel": fulfillment.get("channel"),
		"fulfilled_by": fulfillment.get("fulfilled_by"),
		"ship_by": _when(fulfillment.get("ship_by")),
		"deliver_by": _when(fulfillment.get("deliver_by")),
		"carrier": shipment.get("carrier"),
		"tracking_number": shipment.get("tracking_number"),
		"tracking_url": shipment.get("tracking_url"),
		"shipment_status": shipment.get("status"),
		"shipped_at": _when(shipment.get("shipped_at")),
		"delivered_at": _when(shipment.get("delivered_at")),
		"raw_order": json.dumps(order, indent=1, sort_keys=True, ensure_ascii=False),
	}
	items = [
		{
			"sku": item.get("sku"),
			"title": (item.get("title") or "")[:140] or None,
			"quantity": flt(item.get("quantity")),
			"unit_price": flt(item.get("unit_price")),
			"line_total": flt(item.get("line_total")),
			"tax": flt(item.get("tax")),
			"discount": flt(item.get("discount")),
			"item_status": item.get("status"),
			"currency": currency,
			"hsn_code": item.get("hsn_code"),
			"item_id": item.get("item_id"),
			"listing_id": item.get("listing_id"),
		}
		for item in order.get("items") or []
	]
	return values, items


def _fingerprint(order: dict) -> str:
	"""Changes whenever anything in the order changes."""
	text = json.dumps(order, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
	return hashlib.sha256(text.encode()).hexdigest()


def _latest_shipment(shipments: list[dict]) -> dict:
	"""The shipment that moved last (a re-shipment over the first one)."""
	if not shipments:
		return {}

	def moved(shipment):
		return max(
			(shipment.get(key) or "" for key in ("delivered_at", "in_transit_at", "shipped_at")),
			default="",
		)

	return max(shipments, key=moved)


def _when(value):
	"""A UTC ISO time from the middleware, in the site's time zone (as Frappe stores it)."""
	if not value:
		return None
	try:
		utc = get_datetime(str(value).replace("Z", "+00:00"))
		return convert_utc_to_system_timezone(utc.replace(tzinfo=None)).replace(tzinfo=None)
	except Exception:
		return None


def _address_text(address: dict) -> str | None:
	parts = [
		address.get("name"),
		address.get("company"),
		address.get("line1"),
		address.get("line2"),
		address.get("line3"),
		address.get("landmark"),
		", ".join(p for p in (address.get("city"), address.get("district")) if p),
		" ".join(p for p in (address.get("state"), address.get("postal_code")) if p),
		address.get("country"),
	]
	text = "\n".join(p for p in parts if p)
	return text or None
