# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from frappe_ecom import order_sync

SETTINGS = "Marketplace Order Sync"


class TestMarketplaceOrderSync(IntegrationTestCase):
	def setUp(self):
		# The sync commits as it goes; in a test that would make the changes
		# below permanent. With commits switched off, everything is rolled
		# back after each test.
		self.enterContext(patch.object(frappe.db, "commit"))
		settings = frappe.get_single(SETTINGS)
		settings.set("channels", [])
		settings.recent_days = 3
		settings.recheck_days = 30
		settings.save()

	def test_one_marketplace_can_be_listed_once_per_seller(self):
		settings = frappe.get_single(SETTINGS)
		settings.set("channels", [])
		settings.append("channels", {"marketplace": "Amazon", "seller_id": "A1", "enabled": 1})
		settings.append("channels", {"marketplace": "Amazon", "seller_id": "A2", "enabled": 1})
		settings.save()
		amazon = [(r.marketplace, r.seller_id) for r in settings.channels if r.marketplace == "Amazon"]
		self.assertEqual(amazon, [("Amazon", "A1"), ("Amazon", "A2")])

		settings.append("channels", {"marketplace": "Amazon", "seller_id": " a1 ", "enabled": 1})
		self.assertRaises(frappe.ValidationError, settings.save)

	def test_a_row_without_seller_cannot_sit_beside_named_ones(self):
		settings = frappe.get_single(SETTINGS)
		settings.set("channels", [])
		settings.append("channels", {"marketplace": "Amazon", "enabled": 1})
		settings.append("channels", {"marketplace": "Amazon", "seller_id": "A2", "enabled": 1})
		self.assertRaises(frappe.ValidationError, settings.save)

	@patch("frappe_ecom.order_sync.middleware_client.list_sellers")
	def test_load_sellers_gives_each_account_a_row(self, list_sellers):
		list_sellers.return_value = [
			{"marketplace": "amazon", "seller_id": "A1"},
			{"marketplace": "amazon", "seller_id": "A2"},
			{"marketplace": "shopify", "seller_id": "my-store"},
		]
		message = order_sync.load_sellers()
		self.assertIn("3 seller account", message)
		rows = {(r.marketplace, r.seller_id or "") for r in frappe.get_single(SETTINGS).channels}
		# The empty Amazon row was used for the first account.
		self.assertEqual(
			rows, {("Amazon", "A1"), ("Amazon", "A2"), ("Shopify", "my-store"), ("Flipkart", "")}
		)
		self.assertTrue(frappe.db.exists("Marketplace Seller", {"marketplace": "Amazon", "seller_id": "A2"}))

		# Again: nothing new.
		order_sync.load_sellers()
		self.assertEqual(len(frappe.get_single(SETTINGS).channels), 4)

	@patch("frappe_ecom.order_sync.middleware_client.fetch_orders")
	def test_each_seller_is_synced_with_its_own_seller_id(self, fetch_orders):
		fetch_orders.return_value = {"response": {"orders": [], "complete": True}}
		settings = frappe.get_single(SETTINGS)
		settings.set("channels", [])
		settings.append("channels", {"marketplace": "Amazon", "seller_id": "A2", "enabled": 1})
		settings.save()

		order_sync.sync_marketplace("amazon", seller_id="A2")

		self.assertEqual(fetch_orders.call_args.kwargs["seller_id"], "A2")
		row = next(r for r in frappe.get_single(SETTINGS).channels if r.seller_id == "A2")
		self.assertEqual(row.last_status, "Success")
		self.assertEqual(
			order_sync._sync_job("amazon", "A 2/x", False), "ecom-order-sync-amazon-A_2_x"
		)

	def test_shipment_status_is_shown_in_common_words(self):
		order = {
			"marketplace": "amazon",
			"order_id": "408-0000000-0000001",
			"status": "fulfilled",
			"shipment_status": "out_for_delivery",
			"shipments": [{"status": "OUT_FOR_DELIVERY", "state": "out_for_delivery"}],
		}
		values, _items = order_sync.order_values(order)
		self.assertEqual(values["shipment_status"], "Out For Delivery")
		self.assertEqual(values["marketplace_shipment_status"], "OUT_FOR_DELIVERY")

		# A word the middleware does not know: the marketplace's own is shown.
		order["shipment_status"] = "unknown"
		values, _items = order_sync.order_values(order)
		self.assertEqual(values["shipment_status"], "OUT_FOR_DELIVERY")
