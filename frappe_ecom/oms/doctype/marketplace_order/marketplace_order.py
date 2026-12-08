# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import re

from frappe.model.document import Document


def order_name(marketplace: str | None, seller_id: str | None, order_id: str | None) -> str:
	"""AMAZON-A20Z5SWVBVGY72-171-5945215-2998703, SHOPIFY-4967a2-2-1001,
	FLIPKART-<seller>-OD123...: marketplace, seller ID and order ID. Without a
	seller ID: AMAZON-171-5945215-2998703."""

	def safe(text):
		return re.sub(r"[^A-Za-z0-9_.-]+", "-", text or "").strip("-")

	parts = [(marketplace or "").upper(), safe(seller_id), safe(order_id)]
	return "-".join(part for part in parts if part)


class MarketplaceOrder(Document):
	def autoname(self):
		self.name = order_name(self.marketplace, self.seller_id, self.order_id)
