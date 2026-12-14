"""The single place where this app talks to the Rust marketplace middleware.

Every request carries the site's middleware user ID and API secret:

    X-User-Id: u-01
    Authorization: Bearer <secret>

The secret is read from Marketplace Middleware Settings on each call and is
never logged or returned to the browser.

Every request, successful or not, is recorded in Marketplace Request Log.

A successful call returns {"request": ..., "status": ..., "response": ...}:
the request as it was sent (secret masked) and the middleware's JSON answer.
"""

import json
import time
from urllib.parse import quote

import frappe
import requests
from frappe import _
from frappe.utils import date_diff, getdate

SETTINGS = "Marketplace Middleware Settings"
LOG = "Marketplace Request Log"
# Longest response body kept in a log row, in characters.
MAX_LOGGED_RESPONSE = 200_000
MARKETPLACES = ("amazon", "flipkart", "shopify")
MAX_RANGE_DAYS = 60


def fetch_orders(
	marketplace: str, from_date, to_date, view: str | None = None, seller_id: str | None = None
):
	"""Orders for one marketplace placed between two dates (inclusive).

	`view`: None or "summary" for the short order format, "full" for every
	field (raw marketplace order included).
	`seller_id`: which of the organization's seller accounts on that
	marketplace (for Shopify the store, e.g. my-store). Needed only when the
	organization has more than one there; see `list_sellers`."""
	marketplace = _clean_marketplace(marketplace)
	if not from_date or not to_date:
		frappe.throw(_("From Date and To Date are required."))
	from_date, to_date = getdate(from_date), getdate(to_date)
	if from_date > to_date:
		frappe.throw(_("From Date cannot be after To Date."))
	# Both days count, as the middleware counts them: 1 to 60 is 60 days.
	if date_diff(to_date, from_date) + 1 > MAX_RANGE_DAYS:
		frappe.throw(_("Date range cannot exceed {0} days.").format(MAX_RANGE_DAYS))

	return _get(
		"/api/orders",
		{
			"marketplace": marketplace,
			"from_date": from_date.isoformat(),
			"to_date": to_date.isoformat(),
			**_view(view),
			**_seller(seller_id),
		},
		"Date Range",
	)


def fetch_order(marketplace: str, order_id: str, view: str | None = None, seller_id: str | None = None):
	"""One order from one marketplace, by the marketplace's order ID (see
	fetch_orders for `view` and `seller_id`)."""
	marketplace = _clean_marketplace(marketplace)
	order_id = (order_id or "").strip()
	if not order_id:
		frappe.throw(_("Order ID is required."))

	# The order ID travels in the path; it is passed again only for the log.
	return _get(
		f"/api/orders/{quote(order_id, safe='')}",
		{"marketplace": marketplace, **_view(view), **_seller(seller_id)},
		"Order ID",
		order_id=order_id,
	)


def fetch_stock(
	marketplace: str, seller_id: str | None = None, skus: list[str] | None = None, page: str | None = None
) -> dict:
	"""The stock each listing shows on the marketplace (read only).

	Without `skus`, every listing, a page at a time: while the answer's
	`complete` is false, ask again with `page` = its `next_page`. Flipkart can
	only be asked by SKU, at most 100 at a time."""
	marketplace = _clean_marketplace(marketplace)
	params = {"marketplace": marketplace, **_seller(seller_id)}
	if skus:
		params["skus"] = ",".join(skus)
	if page:
		params["page"] = page
	return _get("/api/stock", params, "Stock")["response"]


def list_sellers() -> list[dict]:
	"""Every seller account this site's organization has connected in the
	middleware: [{"marketplace": "amazon", "seller_id": "A20Z...", ...}, ...]."""
	return _get("/api/sellers", {}, "Sellers")["response"].get("sellers") or []


def shopify_connect(shop: str) -> dict:
	"""Start connecting a Shopify store to this site's organization. The
	answer's `authorize_url` is where the store's owner approves the app."""
	shop = (shop or "").strip()
	if not shop:
		frappe.throw(_("Enter the store's address, for example my-store.myshopify.com."))
	return _request("POST", "/api/shopify/connect", {}, "Shopify Connect", body={"shop": shop})["response"]


def shopify_status(shop: str | None = None) -> dict:
	"""The state of the organization's Shopify stores (`stores`), and of the
	one named by `shop` (or the only one)."""
	params = {"shop": shop.strip()} if shop and shop.strip() else {}
	return _get("/api/shopify/status", params, "Shopify Status")["response"]


def _seller(seller_id: str | None) -> dict:
	seller_id = (seller_id or "").strip()
	return {"seller_id": seller_id} if seller_id else {}


def _view(view: str | None) -> dict:
	if view in (None, "", "summary"):
		return {}
	if view == "full":
		return {"view": "full"}
	frappe.throw(_("View must be summary or full."))


def _clean_marketplace(marketplace: str) -> str:
	marketplace = (marketplace or "").strip().lower()
	if marketplace not in MARKETPLACES:
		frappe.throw(_("Marketplace must be one of: {0}").format(", ".join(MARKETPLACES)))
	return marketplace


def _get(path: str, params: dict, request_type: str, order_id: str | None = None):
	return _request("GET", path, params, request_type, order_id=order_id)


def _request(
	method: str,
	path: str,
	params: dict,
	request_type: str,
	order_id: str | None = None,
	body: dict | None = None,
):
	"""Send one request to the middleware and record it in Marketplace Request Log."""
	settings = frappe.get_single(SETTINGS)
	secret = settings.get_password("api_secret", raise_exception=False)
	if not (settings.base_url and settings.user_id and secret):
		frappe.throw(_("Set the URL, User ID and API Secret in {0} first.").format(SETTINGS))

	headers = {
		"X-User-Id": settings.user_id,
		"Authorization": f"Bearer {secret}",
		"Accept": "application/json",
	}
	# The copy that is shown and logged. The secret must never leave the server.
	shown_headers = {**headers, "Authorization": "Bearer ********"}
	url = settings.base_url + path
	started = time.monotonic()
	# What the log records about this request (not sent anywhere).
	asked = {**params, "order_id": order_id}

	try:
		response = requests.request(
			method,
			url,
			params=params,
			json=body,
			headers=headers,
			timeout=settings.timeout_seconds or 100,
			# Never follow a redirect: it could carry the secret to another host.
			allow_redirects=False,
		)
	except requests.RequestException as error:
		message = _("Could not reach the marketplace middleware. Try again later.")
		_write_log(
			request_type, asked, url, shown_headers, started, error=f"{message} ({type(error).__name__})", method=method
		)
		frappe.throw(message)

	try:
		data = response.json()
	except ValueError:
		data = None
	sent_url = response.request.url

	if response.status_code == 200 and data is not None:
		_write_log(request_type, asked, sent_url, shown_headers, started, response, data, method=method)
		return {
			"request": {"method": method, "url": sent_url, "headers": shown_headers},
			"status": response.status_code,
			"response": data,
		}

	message = _error_message(response)
	_write_log(request_type, asked, sent_url, shown_headers, started, response, data, message, method=method)
	frappe.throw(message)


def _error_message(response) -> str:
	"""The message to show for a response that is not a usable 200."""
	status = response.status_code
	if status == 200:
		return _("The marketplace middleware sent a response that is not JSON.")
	if status == 401:
		# Shown as a normal error, not a 401, so the user's own Frappe session is unaffected.
		return _(
			"The marketplace middleware rejected this site's credentials. Check the User ID and API Secret in {0}."
		).format(SETTINGS)
	# 404: the marketplace is not connected. 502: the marketplace itself
	# (Amazon, Flipkart, Shopify) failed or refused. In both cases the
	# middleware passes on the reason.
	# The middleware explains every other error as {"error": "..."}: 400 bad
	# request, 403, 404 not connected / not found, 429 / 503 / 504 busy or
	# slow, 502 the marketplace itself failed.
	fallback = {
		400: _("The request was not valid."),
		404: _("Not found in the marketplace."),
		429: _("Too many requests for now; try again in a minute."),
		502: _("The marketplace returned an error."),
		503: _("The marketplace is having a temporary problem; try again in a minute."),
		504: _("The marketplace did not answer in time; try again in a minute."),
	}.get(status)
	detail = _error_detail(response)
	if detail or fallback:
		return detail or fallback
	return _("The marketplace middleware returned an error (HTTP {0}).").format(status)


def _write_log(
	request_type, asked, url, shown_headers, started, response=None, data=None, error=None, method="GET"
):
	"""Add one row to Marketplace Request Log. A logging problem never breaks the fetch."""
	pending_writes = frappe.db.transaction_writes
	try:
		if data is not None:
			body = json.dumps(data, indent=1)
		else:
			body = response.text if response is not None else ""
		if len(body) > MAX_LOGGED_RESPONSE:
			body = body[:MAX_LOGGED_RESPONSE] + "\n... (cut: the response was longer than the log keeps)"
		answer = data if isinstance(data, dict) else {}

		frappe.get_doc(
			{
				"doctype": LOG,
				"marketplace": asked.get("marketplace"),
				"request_type": request_type,
				"status": "Failed" if error else "Success",
				# 0: the middleware could not be reached at all.
				"status_code": response.status_code if response is not None else 0,
				"requested_at": frappe.utils.now_datetime(),
				"requested_by": frappe.session.user,
				"duration_ms": int((time.monotonic() - started) * 1000),
				"from_date": asked.get("from_date"),
				"to_date": asked.get("to_date"),
				"order_id": asked.get("order_id"),
				"seller_id": asked.get("seller_id") or answer.get("seller_id"),
				"source": answer.get("source"),
				"order_count": answer.get("count", 1 if answer.get("order") else 0),
				"error": frappe.utils.strip_html(error) if error else None,
				"method": method,
				"url": url,
				"request_headers": json.dumps(shown_headers, indent=1),
				"response": body,
			}
		).insert(ignore_permissions=True)
		# Saved straight away (a failed fetch raises an error afterwards, which
		# would otherwise undo this row), but only when that commits nothing
		# else: called inside someone's unfinished work, the row waits for it.
		if not frappe.flags.in_test and not pending_writes:
			frappe.db.commit()
	except Exception:
		frappe.log_error(title="Could not write Marketplace Request Log")


def _error_detail(response) -> str | None:
	"""The middleware's own message, expected as {"error": "..."}."""
	try:
		detail = response.json().get("error")
	except (ValueError, AttributeError):
		return None
	return frappe.utils.escape_html(detail) if isinstance(detail, str) and detail else None
