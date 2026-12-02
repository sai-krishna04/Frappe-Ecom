# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import re

from frappe.model.document import Document


class MarketplaceOrder(Document):
	def autoname(self):
		# AMAZON-408-9556995-5741110, SHOPIFY-1001, FLIPKART-OD12345...
		order_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", self.order_id or "").strip("-")
		self.name = f"{(self.marketplace or '').upper()}-{order_id}"
