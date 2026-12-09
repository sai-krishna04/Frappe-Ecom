"""Background order sync: fetch orders from the marketplaces through the
middleware and keep one Marketplace Order per order.

    every 15 minutes  sync_recent()   orders placed in the last `recent_days`
    once a day        sync_recheck()  orders placed in the last `recheck_days`,
                                      to catch later changes (shipped,
                                      delivered, cancelled, returned)
    on request        sync_now()      the "Sync Now" buttons

Each row of Marketplace Order Sync's table is one seller account (a
marketplace and, when the organization has several there, the seller ID) and
syncs in its own background job. The 15-minute sync and the daily re-check
have separate jobs (so neither crowds out the other), and every sync or
import of one seller account holds that account's lock in Redis, so two of
them never run at the same time, on any worker or host.

No order is stored twice: each order has a unique `order_key`
(marketplace:seller ID:internal ID) and a unique name
(AMAZON-<seller>-408-..., SHOPIFY-<store>-1001).
An order already stored is only saved again when something in it changed,
and every such save is kept in the order's version history (status
pending -> shipped -> delivered ...).
"""

import hashlib
import json
import re
from contextlib import contextmanager
from datetime import timezone

import frappe
from frappe import _
from frappe.utils import add_days, convert_utc_to_system_timezone, flt, get_datetime, getdate, now_datetime, today

from frappe_ecom import middleware_client

SETTINGS = "Marketplace Order Sync"
ORDER = "Marketplace Order"
CHANNEL = "Marketplace Sync Channel"
# The middleware's code -> the label stored in Marketplace Order.
MARKETPLACES = {"amazon": "Amazon", "flipkart": "Flipkart", "shopify": "Shopify"}
# One middleware request covers at most this many days, so a long re-check
# stays well inside the request timeout.
WINDOW_DAYS = 7
# A sync or import waits this long for another one of the same marketplace.
LOCK_WAIT = 25 * 60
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
def sync_now(marketplace: str | None = None, full: int | str = 0, seller_id: str | None = None):
	"""The "Sync Now" / "Re-check Now" buttons. Queues the sync and returns.

	Every enabled seller account, or those of one marketplace (and seller)."""
	frappe.only_for("System Manager")
	full = bool(int(full or 0))
	channels = _chosen_channels(marketplace, seller_id)
	queued = [channel for channel in channels if _enqueue(*channel, full)]
	if not queued:
		return _("A sync is already running for these marketplaces.")
	names = ", ".join(_label(*channel) for channel in queued)
	return _("Sync queued for {0}. Refresh in a minute to see the result.").format(names)


def _chosen_channels(marketplace: str | None, seller_id: str | None) -> list[tuple[str, str]]:
	channels = _enabled_channels()
	if marketplace:
		code = _code(marketplace)
		channels = [c for c in channels if c[0] == code]
		if seller_id is not None:
			channels = [c for c in channels if c[1] == (seller_id or "").strip()]
	if not channels:
		frappe.throw(_("No marketplace is enabled in {0}.").format(SETTINGS))
	return channels


def _enqueue_all(full: bool):
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enable_sync:
		return
	for code, seller in _enabled_channels():
		_enqueue(code, seller, full)


def _enabled_channels() -> list[tuple[str, str]]:
	"""(marketplace code, seller ID or "") of every enabled row."""
	settings = frappe.get_doc(SETTINGS)
	settings.add_missing_channels()
	return [(_code(row.marketplace), (row.seller_id or "").strip()) for row in settings.channels if row.enabled]


def _label(code: str, seller: str) -> str:
	return f"{MARKETPLACES[code]} {seller}" if seller else MARKETPLACES[code]


def _job_part(code: str, seller: str) -> str:
	"""amazon, or amazon-<seller> with anything unusual replaced."""
	return f"{code}-{re.sub(r'[^A-Za-z0-9._-]', '_', seller)}" if seller else code


def _sync_job(code: str, seller: str, full: bool) -> str:
	return f"ecom-order-{'recheck' if full else 'sync'}-{_job_part(code, seller)}"


def _enqueue(code: str, seller: str, full: bool) -> bool:
	"""Queue one seller account's sync unless the same kind of sync is already
	queued or running, or that account's past-orders import is running (it
	covers the same orders and shares the account's rate limit).

	The 15-minute sync and the daily re-check are separate jobs: if one is
	running when the other is due, the other waits for the account's lock
	instead of being skipped."""
	job_id = _sync_job(code, seller, full)
	if frappe.utils.background_jobs.is_job_enqueued(job_id) or _importing(code, seller):
		return False
	frappe.enqueue(
		"frappe_ecom.order_sync.sync_marketplace",
		queue="long",
		timeout=1800,
		job_id=job_id,
		deduplicate=True,
		marketplace=code,
		full=full,
		seller_id=seller,
	)
	return True


@frappe.whitelist()
def load_sellers() -> str:
	"""The "Load Sellers" button: ask the middleware which seller accounts
	this site's organization has connected, and give each its own row in
	Marketplace Order Sync (and its Marketplace Seller record).

	A row of that marketplace still without a seller ID is used for the first
	account found; rows of accounts no longer connected are left as they are
	and named in the answer."""
	frappe.only_for("System Manager")
	sellers = middleware_client.list_sellers()
	settings = frappe.get_doc(SETTINGS)
	settings.add_missing_channels()
	added, found = [], set()
	for entry in sellers:
		code = (entry.get("marketplace") or "").lower()
		seller = (entry.get("seller_id") or "").strip()
		if code not in MARKETPLACES or not seller:
			continue
		found.add((code, seller))
		_seller(MARKETPLACES[code], seller)
		if any(_is_row(row, code, seller) for row in settings.channels):
			continue
		blank = next((row for row in settings.channels if _is_row(row, code, "")), None)
		if blank:
			blank.seller_id = seller
		else:
			settings.append("channels", {"marketplace": MARKETPLACES[code], "seller_id": seller, "enabled": 1})
		added.append(_label(code, seller))
	settings.save()
	missing = [
		_label(_code(row.marketplace), row.seller_id)
		for row in settings.channels
		if row.seller_id and (_code(row.marketplace), row.seller_id.strip()) not in found
	]
	# Seller IDs come from outside: shown as text, never as HTML.
	esc = frappe.utils.escape_html
	parts = [_("{0} seller account(s) connected in the middleware.").format(len(found))]
	if added:
		parts.append(_("Added: {0}.").format(esc(", ".join(added))))
	if missing:
		parts.append(_("Not connected any more (left as they are): {0}.").format(esc(", ".join(missing))))
	return " ".join(parts)


def _code(marketplace: str | None) -> str:
	code = (marketplace or "").strip().lower()
	if code not in MARKETPLACES:
		frappe.throw(_("Marketplace must be one of: {0}").format(", ".join(MARKETPLACES.values())))
	return code


# ---------------------------------------------------------- past orders import
#
# Once, to fill Marketplace Order with every order from `import_from_date`
# until today. It walks forward in 7-day windows and records after each
# window how far it got (`imported_until`), so a stopped import continues
# where it left off. Rate limits and network drops are waited out instead of
# ending the import.

IMPORT_TIMEOUT = 6 * 3600
# Waits before trying a window again: rate limit / network trouble.
RATE_LIMIT_WAIT, NETWORK_WAIT = 60, 30
MAX_WINDOW_TRIES = 10


@frappe.whitelist()
def import_now(marketplace: str | None = None, seller_id: str | None = None):
	"""The "Import All Past Orders" button."""
	frappe.only_for("System Manager")
	queued = []
	for code, seller in _chosen_channels(marketplace, seller_id):
		if _importing(code, seller):
			continue
		frappe.enqueue(
			"frappe_ecom.order_sync.import_history",
			queue="long",
			timeout=IMPORT_TIMEOUT,
			job_id=_import_job(code, seller),
			deduplicate=True,
			marketplace=code,
			seller_id=seller,
		)
		queued.append(_label(code, seller))
	if not queued:
		return _("The import is already running.")
	return _("Importing past orders from {0} in the background. Progress shows in the Marketplaces table.").format(
		", ".join(queued)
	)


def _import_job(code: str, seller: str = "") -> str:
	return f"ecom-order-import-{_job_part(code, seller)}"


class Busy(Exception):
	"""Another sync or import of the same seller account holds its lock."""


@contextmanager
def _marketplace_lock(code: str, seller: str, wait: float):
	"""One sync or import per seller account at a time, across every worker
	and host (a Redis lock). Waits up to `wait` seconds, then raises Busy. The
	lock expires on its own if its holder dies."""
	lock = frappe.cache.lock(
		frappe.cache.make_key(f"ecom-order-lock:{_job_part(code, seller)}"),
		timeout=IMPORT_TIMEOUT + 600,
		blocking_timeout=wait,
	)
	if not lock.acquire():
		raise Busy(code)
	try:
		yield
	finally:
		try:
			lock.release()
		except Exception:
			pass  # expired meanwhile


def _importing(code: str, seller: str = "") -> bool:
	return frappe.utils.background_jobs.is_job_enqueued(_import_job(code, seller))


def import_history(marketplace: str, from_date: str | None = None, seller_id: str | None = None) -> dict:
	"""Store every order of one seller account from `import_from_date` to today.

	Only one import per account runs at a time, however it was started."""
	code, seller = _code(marketplace), (seller_id or "").strip()
	try:
		with _marketplace_lock(code, seller, wait=LOCK_WAIT):
			return _import_history(code, seller, from_date)
	except Busy:
		_set_import(
			_channel_row(code, seller), "Failed", None, _("Another sync of this marketplace kept running; try again.")
		)
		return {}


def _import_history(code: str, seller: str = "", from_date: str | None = None) -> dict:
	import time

	settings = frappe.get_doc(SETTINGS)
	row = _channel_row(code, seller)
	# `from_date` overrides the setting for this run (e.g. one marketplace's
	# whole history).
	first_day = getdate(from_date or settings.import_from_date or add_days(today(), -730))
	last_day = getdate(today())
	# Continue a stopped import; a finished one starts again from the beginning.
	if row.imported_until and row.import_status != "Done" and not from_date:
		start = max(getdate(add_days(row.imported_until, 1)), first_day)
	else:
		start = first_day

	counts = {"fetched": 0, "created": 0, "updated": 0, "unchanged": 0, "failed": 0}
	note = ""
	_set_import(row, "Running", None, _("Starting from {0}").format(start))
	window_days = WINDOW_DAYS
	tries = 0
	shopify_cutoff = None
	# The first day whose orders may be incomplete (an answer cut short, or an
	# order that could not be stored). "Imported Up To" never moves past it, so
	# pressing the button again fetches those days again.
	first_gap = None

	while start <= last_day:
		end = min(getdate(add_days(start, window_days - 1)), last_day)
		try:
			answer = middleware_client.fetch_orders(code, start, end, view="full", seller_id=seller)["response"]
		except Exception as exc:
			frappe.db.rollback()
			error = _plain(exc)
			lower = error.lower()
			if "last 60 days" in lower and shopify_cutoff is None:
				# Shopify without read_all_orders: only the last 60 days exist
				# for us. Jump there once; if even that is refused, it is an
				# ordinary error (no endless loop when the clocks disagree).
				shopify_cutoff = getdate(add_days(today(), -58))
				if start < shopify_cutoff:
					start = shopify_cutoff
					note = _("Shopify gave only the last 60 days (the app lacks read_all_orders). ")
					continue
			tries += 1
			waitable = any(word in lower for word in ("too many", "in time", "reach", "temporary", "throttl"))
			if waitable and tries < MAX_WINDOW_TRIES:
				if "in time" in lower and window_days > 1:
					# Too slow for the timeout: fewer days per request.
					window_days = max(1, window_days // 2)
				time.sleep(RATE_LIMIT_WAIT if ("too many" in lower or "throttl" in lower) else NETWORK_WAIT)
				continue
			message = _("Stopped at {0}: {1}").format(start, error)
			_set_import(row, "Failed", _last_good_day(first_gap, start), message, counts, note)
			return counts
		tries = 0
		if answer.get("complete") is False and window_days > 1:
			# More orders than one answer holds: ask for fewer days.
			window_days = max(1, window_days // 2)
			continue
		failed_before = counts["failed"]
		for order in answer.get("orders") or []:
			counts["fetched"] += 1
			try:
				counts[_store_with_retry(order)] += 1
				frappe.db.commit()
			except Exception:
				frappe.db.rollback()
				counts["failed"] += 1
				frappe.log_error(
					title=f"Order import: could not store a {_label(code, seller)} order",
					message=frappe.get_traceback(),
				)
		if answer.get("complete") is False or counts["failed"] > failed_before:
			first_gap = first_gap or start
			if answer.get("complete") is False:
				note += _("{0} had more orders than one answer holds; some may be missing. ").format(start)
		_set_import(row, "Running", _last_good_day(first_gap, getdate(add_days(end, 1))), None, counts, note)
		start = getdate(add_days(end, 1))
		window_days = WINDOW_DAYS

	if first_gap:
		message = _("Some orders from {0} on may be missing; press Import again to fetch them again.").format(
			first_gap
		)
		_set_import(row, "Failed", _last_good_day(first_gap, last_day), message, counts, note)
	else:
		_set_import(row, "Done", last_day, None, counts, note)
	return counts


def _last_good_day(first_gap, next_start):
	"""The last day known to be complete: before the first gap, else the day
	before `next_start`. None when nothing is complete yet."""
	day = getdate(add_days(first_gap or next_start, -1))
	return day


def _is_row(row, code: str, seller: str) -> bool:
	return row.marketplace == MARKETPLACES[code] and (row.seller_id or "").strip() == seller


def _channel_row(code: str, seller: str = ""):
	"""The table row of this seller account (added if missing)."""
	settings = frappe.get_doc(SETTINGS)
	row = next((r for r in settings.channels if _is_row(r, code, seller)), None)
	if row is None or row.is_new():
		settings.add_missing_channels()
		if not any(_is_row(r, code, seller) for r in settings.channels):
			settings.append("channels", {"marketplace": MARKETPLACES[code], "seller_id": seller, "enabled": 1})
		settings.save(ignore_permissions=True)
		frappe.db.commit()
		row = next(r for r in settings.channels if _is_row(r, code, seller))
	return row


def _set_import(row, status, imported_until, message, counts=None, note=""):
	"""Record the import's progress on the marketplace's row, straight away."""
	result = message or ""
	if counts is not None:
		done = _("{fetched} orders: {created} new, {updated} updated, {unchanged} unchanged").format(**counts)
		if counts["failed"]:
			done += _(", {0} failed").format(counts["failed"])
		result = "\n".join(p for p in (message, done, note.strip()) if p)
	values = {"import_status": status, "import_result": result}
	if imported_until is not None:
		values["imported_until"] = imported_until
	frappe.db.set_value(CHANNEL, row.name, values, update_modified=False)
	frappe.db.commit()


# ---------------------------------------------------------------- the sync


def sync_marketplace(marketplace: str, full: bool = False, seller_id: str | None = None) -> dict:
	"""Fetch one seller account's orders and store them. Returns the counts."""
	code, seller = _code(marketplace), (seller_id or "").strip()
	try:
		with _marketplace_lock(code, seller, wait=LOCK_WAIT):
			return _sync_marketplace(code, full, seller)
	except Busy:
		# Another sync or the import held the marketplace the whole time; the
		# next scheduled run tries again.
		return {}


def _sync_marketplace(code: str, full: bool, seller: str = "") -> dict:
	settings = frappe.get_doc(SETTINGS)
	days = settings.recheck_days if full else settings.recent_days
	days = min(max(int(days or 1), 1), 60)

	counts = {"fetched": 0, "created": 0, "updated": 0, "unchanged": 0, "failed": 0}
	started = now_datetime()
	error, status = None, "Success"
	first_day = getdate(add_days(today(), -(days - 1)))
	last_day = getdate(today())

	window_start = first_day
	window_days = WINDOW_DAYS
	while window_start <= last_day:
		window_end = min(getdate(add_days(window_start, window_days - 1)), last_day)
		try:
			answer = middleware_client.fetch_orders(
				code, window_start, window_end, view="full", seller_id=seller
			)["response"]
		except Exception as exc:
			frappe.db.rollback()
			error = _plain(exc)
			lower = error.lower()
			if "in time" in lower and window_days > 1:
				# Too slow for the timeout: try fewer days at once.
				window_days = max(1, window_days // 2)
				continue
			not_connected = "not connected" in lower or "connect it again" in lower
			status = "Not Connected" if not_connected else "Failed"
			break
		if answer.get("complete") is False and window_days > 1:
			# More orders than one answer holds: ask for fewer days.
			window_days = max(1, window_days // 2)
			continue
		orders = answer.get("orders") or []
		counts["fetched"] += len(orders)
		for order in orders:
			try:
				counts[_store_with_retry(order)] += 1
				frappe.db.commit()
			except Exception:
				frappe.db.rollback()
				counts["failed"] += 1
				frappe.log_error(
					title=f"Order sync: could not store a {_label(code, seller)} order",
					message=frappe.get_traceback(),
				)
		if answer.get("complete") is False:
			status = "Failed"
			error = _("The marketplace returned only part of the orders for {0}.").format(window_start)
		window_start = getdate(add_days(window_end, 1))
		window_days = WINDOW_DAYS

	if status == "Success" and counts["failed"]:
		status = "Failed"
		error = error or _("{0} order(s) could not be stored; see Error Log.").format(counts["failed"])
	_record_result(code, full, started, status, counts, error, seller)
	return counts


def _record_result(code, full, started, status, counts, error, seller=""):
	"""Write the result on the seller account's row in Marketplace Order Sync.

	Written straight to the row, so syncs of different accounts running at the
	same time do not overwrite each other's results."""
	row = _channel_row(code, seller)
	result = _("{fetched} fetched: {created} new, {updated} updated, {unchanged} unchanged").format(**counts)
	if counts["failed"]:
		result += _(", {0} failed").format(counts["failed"])
	values = {
		"last_sync_at": started,
		"last_status": status,
		"last_result": result if status != "Not Connected" else _("Not connected (or the connection expired) in the middleware."),
		"last_error": error,
	}
	if full:
		values["last_full_sync_at"] = started
	frappe.db.set_value(CHANNEL, row.name, values, update_modified=False)
	frappe.db.commit()


def _plain(exc: Exception) -> str:
	return frappe.utils.strip_html(str(exc)) or type(exc).__name__


# ---------------------------------------------------------------- one order


def _store_with_retry(order: dict) -> str:
	"""store_order, tried once more if another job changed the same order at
	the same moment (a database write conflict)."""
	try:
		return store_order(order)
	except (frappe.QueryDeadlockError, frappe.TimestampMismatchError):
		# e.g. your own code saved the same order at the same moment.
		frappe.db.rollback()
		return store_order(order)


def store_order(order: dict) -> str:
	"""Create or update the Marketplace Order for one common-format order.

	Returns "created", "updated" or "unchanged"."""
	values, items = order_values(order)
	values["sync_hash"] = _fingerprint(order)
	existing = _existing(values)

	if existing and existing.sync_hash == values["sync_hash"]:
		return "unchanged"
	if not existing:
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
			existing = _existing(values)
			if not existing:
				raise

	if not values.get("seller_id"):
		# The middleware could not tell the seller this time: keep the one the
		# order already has, so its users do not lose sight of it.
		for field in ("seller", "seller_id", "order_key"):
			values.pop(field, None)
	name = _rename_if_needed(existing.name, values)
	doc = frappe.get_doc(ORDER, name)
	doc.update(values)
	_update_items(doc, items)
	doc.last_synced_at = now_datetime()
	doc.save(ignore_permissions=True)
	return "updated"


def _order_key(code: str, seller_id: str | None, order_ref: str) -> str:
	"""amazon:A20Z5SWVBVGY72:171-..., shopify:4967a2-2:<internal ID>: two sellers
	may have the same order number, so the seller is part of the key."""
	return f"{code}:{(seller_id or '').strip()}:{order_ref}"


def _existing(values: dict):
	"""The stored order for these values: by its key, or, when the middleware
	sent no seller ID, the one order of that number on that marketplace."""
	found = frappe.db.get_value(ORDER, {"order_key": values["order_key"]}, ["name", "sync_hash"], as_dict=True)
	if found or values.get("seller_id"):
		return found
	code, _seller_part, ref = values["order_key"].split(":", 2)
	ref = ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
	matches = frappe.get_all(
		ORDER,
		filters={"order_key": ["like", f"{code}:%:{ref}"]},
		fields=["name", "sync_hash"],
		limit=2,
	)
	return matches[0] if len(matches) == 1 else None


def _update_items(doc, items: list[dict]):
	"""Update the order's item rows in place, matched by the marketplace's
	item ID (else SKU and position), so rows keep their names and anything
	linked to a row stays linked. New items are added, gone ones removed."""

	def key(row, position):
		return row.get("item_id") or f"{row.get('sku') or ''}#{position}"

	old = {key(row.as_dict(), n): row for n, row in enumerate(doc.items)}
	rows = []
	for n, item in enumerate(items):
		row = old.pop(key(item, n), None)
		if row is None:
			row = doc.append("items", {})
		row.update(item)
		rows.append(row)
	for n, row in enumerate(rows, start=1):
		row.idx = n
	doc.items = rows


def _rename_if_needed(name: str, values: dict) -> str:
	"""Give an order stored under an older name its current one, before it is
	saved (so hooks on the save see the final name). Its history moves along."""
	from frappe_ecom.oms.doctype.marketplace_order.marketplace_order import order_name

	current = frappe.db.get_value(ORDER, name, ["marketplace", "seller_id", "order_id"], as_dict=True)
	seller_id = values.get("seller_id") or current.seller_id
	wanted = order_name(values.get("marketplace") or current.marketplace, seller_id, values.get("order_id"))
	if wanted != name and not frappe.db.exists(ORDER, wanted):
		frappe.rename_doc(ORDER, name, wanted, force=True, show_alert=False)
		return wanted
	return name


def _seller(marketplace: str, seller_id: str | None) -> str | None:
	"""The Marketplace Seller record for an order, created the first time a
	seller's order arrives (with no users yet: only System Managers see it)."""
	seller_id = (seller_id or "").strip()
	if not seller_id:
		return None
	name = frappe.db.get_value("Marketplace Seller", {"marketplace": marketplace, "seller_id": seller_id})
	if name:
		return name
	doc = frappe.get_doc({"doctype": "Marketplace Seller", "marketplace": marketplace, "seller_id": seller_id})
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:
		frappe.db.rollback()
		return frappe.db.get_value("Marketplace Seller", {"marketplace": marketplace, "seller_id": seller_id})
	return doc.name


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
		"seller": _seller(MARKETPLACES[code], order.get("seller_id")),
		"seller_id": (order.get("seller_id") or "").strip() or None,
		"order_id": order_id,
		"marketplace_order_id": internal_id,
		# Shopify's internal ID never changes; elsewhere the order ID is the ID.
		"order_key": _order_key(code, order.get("seller_id"), internal_id or order_id),
		"test_order": 1 if order.get("test") else 0,
		"status": _status(order),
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
		"shipment_status": _shipment_status(order) or shipment.get("status"),
		"marketplace_shipment_status": shipment.get("status"),
		"shipped_at": _when(shipment.get("shipped_at")),
		"delivered_at": _when(shipment.get("delivered_at")),
		# Compact: every change is kept in the order's version history.
		"raw_order": json.dumps(order, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
	}
	items = [
		{
			"sku": item.get("sku"),
			"title": item.get("title"),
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
	return _fit(ORDER, values), [_fit(ITEM, item) for item in items]


ITEM = "Marketplace Order Item"


def _fit(doctype: str, values: dict) -> dict:
	"""Cut text to what each Data field holds (140 characters unless set
	otherwise), so one long courier name or reason never stops an order."""
	meta = frappe.get_meta(doctype)
	for field, value in values.items():
		df = meta.get_field(field)
		if df and df.fieldtype == "Data" and isinstance(value, str):
			limit = df.length or 140
			if len(value) > limit:
				values[field] = value[: limit - 1] + "…"
	return values


def _status(order: dict) -> str:
	"""The order's status. A status this app does not know yet is logged (once
	per sync process) and stored as Open, its marketplace status kept."""
	status = order.get("status")
	if status in STATUSES:
		return STATUSES[status]
	if status not in _UNKNOWN_SEEN:
		_UNKNOWN_SEEN.add(status)
		frappe.log_error(
			title=f"Order sync: unknown order status {status!r}",
			message=f"{order.get('marketplace')} order {order.get('order_id')} was stored as Open.",
		)
	return "Open"


_UNKNOWN_SEEN: set = set()


def _fingerprint(order: dict) -> str:
	"""Changes whenever anything in the order changes."""
	text = json.dumps(order, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
	return hashlib.sha256(text.encode()).hexdigest()


def _shipment_status(order: dict) -> str | None:
	"""Where the order's parcels are, in the middleware's common words
	("out_for_delivery" -> "Out For Delivery"). None when it does not know."""
	state = order.get("shipment_status")
	if not state or state == "unknown":
		return None
	return str(state).replace("_", " ").title()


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
		moment = get_datetime(str(value).replace("Z", "+00:00"))
		if moment.tzinfo is not None:
			# Any offset (+05:30, ...) to UTC first, then to the site's zone.
			moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
		return convert_utc_to_system_timezone(moment).replace(tzinfo=None)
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
