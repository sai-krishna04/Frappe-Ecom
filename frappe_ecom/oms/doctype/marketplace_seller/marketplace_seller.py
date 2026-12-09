# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from frappe_ecom.oms.doctype.marketplace_order.marketplace_order import order_name
from frappe_ecom.permissions import clear_cache


class MarketplaceSeller(Document):
	def autoname(self):
		# AMAZON-A20Z5SWVBVGY72: the same prefix its orders are named with.
		self.name = order_name(self.marketplace, self.seller_id, None)

	def validate(self):
		self.seller_id = (self.seller_id or "").strip()
		if not self.seller_name:
			self.seller_name = f"{self.marketplace} {self.seller_id}"

	# Who sees which seller is cached; any change to a seller clears it, so a
	# removed user loses access straight away.
	def on_update(self):
		clear_cache()

	def on_trash(self):
		clear_cache()

	def after_rename(self, old, new, merge=False):
		clear_cache()
