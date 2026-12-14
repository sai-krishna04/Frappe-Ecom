# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from frappe_ecom import api


def answer(*statuses):
	orders = [{"order_id": str(i), "seller_id": "S1", "shipment_status": s} for i, s in enumerate(statuses)]
	return {"status": 200, "request": {"url": "x"}, "response": {"orders": orders, "count": len(orders)}}


class TestOrdersPage(IntegrationTestCase):
	def setUp(self):
		self.enterContext(patch.object(frappe.db, "commit"))
		frappe.db.savepoint("orders_page_test")
		self.addCleanup(frappe.db.rollback, save_point="orders_page_test")
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def fetch(self, *statuses, **kwargs):
		with patch.object(api.middleware_client, "fetch_orders", return_value=answer(*statuses)) as fetch:
			args = {"marketplace": "amazon", "from_date": add_days(today(), -6), "to_date": today(), **kwargs}
			return api.get_orders(**args), fetch

	def test_at_most_30_days(self):
		self.fetch(from_date=add_days(today(), -29))  # 30 days: fine
		with self.assertRaises(frappe.ValidationError):
			self.fetch(from_date=add_days(today(), -30))  # 31 days

	def test_only_the_shipment_status_asked_for(self):
		result, _ = self.fetch("delivered", "cancelled", "returned", None, status="cancelled,returned")
		self.assertEqual([o["order_id"] for o in result["response"]["orders"]], ["1", "2"])
		self.assertEqual(result["response"]["count"], 2)
		result, _ = self.fetch("delivered", None, status="unknown")
		self.assertEqual([o["order_id"] for o in result["response"]["orders"]], ["1"])
		result, _ = self.fetch("delivered", "cancelled")
		self.assertEqual(len(result["response"]["orders"]), 2)
		with self.assertRaises(frappe.ValidationError):
			self.fetch(status="shipped_somewhere")

	def test_all_lists_every_seller(self):
		for marketplace in ("Amazon", "Flipkart", "Shopify"):
			frappe.get_doc(
				{"doctype": "Marketplace Seller", "marketplace": marketplace, "seller_id": f"PAGETEST{marketplace}"}
			).insert(ignore_permissions=True)
		targets = api.get_fetch_targets()
		mine = {t["marketplace"] for t in targets if t["seller_id"].startswith("PAGETEST")}
		self.assertEqual(mine, {"amazon", "flipkart", "shopify"})
