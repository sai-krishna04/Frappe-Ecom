# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from frappe_ecom import middleware_client

SETTINGS = "Marketplace Middleware Settings"


def response(status=200, body=None):
	fake = MagicMock()
	fake.status_code = status
	fake.json.return_value = body if body is not None else {}
	fake.text = str(body)
	fake.request.url = "http://127.0.0.1:3000/sent"
	return fake


class TestMarketplaceMiddlewareSettings(IntegrationTestCase):
	def setUp(self):
		settings = frappe.get_single(SETTINGS)
		settings.update(
			{"base_url": "http://127.0.0.1:3000/", "user_id": "u-01", "api_secret": "test-secret"}
		)
		settings.save()

	def test_trailing_slash_is_removed(self):
		self.assertEqual(frappe.get_single(SETTINGS).base_url, "http://127.0.0.1:3000")

	def test_plain_http_to_another_host_is_rejected(self):
		settings = frappe.get_single(SETTINGS)
		settings.base_url = "http://middleware.example.com"
		self.assertRaises(frappe.ValidationError, settings.save)
		# A fresh copy: the refused save left this one marked as changed.
		settings = frappe.get_single(SETTINGS)
		settings.base_url = "https://middleware.example.com"
		settings.save()

	def test_user_id_format_is_enforced(self):
		settings = frappe.get_single(SETTINGS)
		settings.user_id = "admin"
		self.assertRaises(frappe.ValidationError, settings.save)

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_date_range_request_carries_credentials(self, get):
		get.return_value = response(body={"orders": []})

		result = middleware_client.fetch_orders("Amazon", "2026-11-01", "2026-11-24")

		self.assertEqual(result["response"], {"orders": []})
		self.assertEqual(result["status"], 200)
		# The copy of the request shown to the user must not contain the secret.
		self.assertNotIn("test-secret", str(result["request"]))
		args, kwargs = get.call_args
		self.assertEqual(args, ("GET", "http://127.0.0.1:3000/api/orders"))
		self.assertEqual(
			kwargs["params"],
			{"marketplace": "amazon", "from_date": "2026-11-01", "to_date": "2026-11-24"},
		)
		self.assertEqual(kwargs["headers"]["X-User-Id"], "u-01")
		self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-secret")
		self.assertFalse(kwargs["allow_redirects"])

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_order_id_is_escaped_in_the_path(self, get):
		get.return_value = response(body={"order_id": "a/b"})

		middleware_client.fetch_order("shopify", "a/b")

		args, kwargs = get.call_args
		self.assertEqual(args[1], "http://127.0.0.1:3000/api/orders/a%2Fb")
		self.assertEqual(kwargs["params"], {"marketplace": "shopify"})

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_invalid_input_never_reaches_the_middleware(self, get):
		bad_calls = [
			lambda: middleware_client.fetch_orders("ebay", "2026-11-01", "2026-11-02"),
			lambda: middleware_client.fetch_orders("amazon", "2026-11-02", "2026-11-01"),
			lambda: middleware_client.fetch_orders("amazon", "2026-01-01", "2026-11-01"),
			lambda: middleware_client.fetch_orders("amazon", "", "2026-11-01"),
			lambda: middleware_client.fetch_order("amazon", "  "),
		]
		for call in bad_calls:
			self.assertRaises(frappe.ValidationError, call)
		get.assert_not_called()

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_middleware_errors_become_frappe_errors(self, get):
		for status in (400, 401, 404, 500):
			get.return_value = response(status, {"error": "nope"})
			self.assertRaises(
				frappe.ValidationError, middleware_client.fetch_order, "flipkart", "OD1"
			)

	@patch("frappe_ecom.middleware_client.requests.request", side_effect=requests.ConnectionError("down"))
	def test_unreachable_middleware_becomes_a_frappe_error(self, get):
		self.assertRaises(frappe.ValidationError, middleware_client.fetch_order, "amazon", "1")

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_missing_secret_is_reported_before_any_request(self, get):
		frappe.db.delete("__Auth", {"doctype": SETTINGS, "fieldname": "api_secret"})
		self.assertRaises(frappe.ValidationError, middleware_client.fetch_order, "amazon", "1")
		get.assert_not_called()

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_the_seller_is_sent_when_chosen(self, request):
		request.return_value = response(body={"orders": []})
		middleware_client.fetch_orders("amazon", "2026-11-01", "2026-11-02", seller_id=" A2 ")
		self.assertEqual(request.call_args.kwargs["params"]["seller_id"], "A2")
		middleware_client.fetch_orders("amazon", "2026-11-01", "2026-11-02", seller_id="")
		self.assertNotIn("seller_id", request.call_args.kwargs["params"])

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_sellers_are_listed(self, request):
		request.return_value = response(
			body={"sellers": [{"marketplace": "amazon", "seller_id": "A1"}], "count": 1}
		)
		self.assertEqual(middleware_client.list_sellers(), [{"marketplace": "amazon", "seller_id": "A1"}])
		self.assertEqual(request.call_args.args, ("GET", "http://127.0.0.1:3000/api/sellers"))

	@patch("frappe_ecom.middleware_client.requests.request")
	def test_connecting_a_shopify_store_posts_the_shop(self, request):
		url = "https://my-store.myshopify.com/admin/oauth/authorize?client_id=x"
		request.return_value = response(body={"shop": "my-store.myshopify.com", "authorize_url": url})
		from frappe_ecom import api

		answer = api.shopify_connect("my-store")
		self.assertEqual(answer["authorize_url"], url)
		args, kwargs = request.call_args
		self.assertEqual(args, ("POST", "http://127.0.0.1:3000/api/shopify/connect"))
		self.assertEqual(kwargs["json"], {"shop": "my-store"})

		# An address anywhere but the store itself is never passed on.
		request.return_value = response(
			body={"shop": "my-store.myshopify.com", "authorize_url": "https://evil.example/x"}
		)
		self.assertRaises(frappe.ValidationError, api.shopify_connect, "my-store")

	def test_endpoints_require_system_manager(self):
		from frappe_ecom import api

		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, api.get_order, "amazon", "1")
			self.assertRaises(frappe.PermissionError, api.shopify_connect, "my-store")
			self.assertRaises(frappe.PermissionError, api.shopify_status)
