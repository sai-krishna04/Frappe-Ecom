# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ecom.item_matching import check_link


class MarketplaceListing(Document):
	def autoname(self):
		# SHOPIFY-4967a2-2:47237349802296, AMAZON-A20Z..:NMTS-T3M02-GN1-2XL
		self.name = f"{self.seller}:{self.listing_key}"

	def validate(self):
		self.marketplace = frappe.db.get_value("Marketplace Seller", self.seller, "marketplace")
		if self.flags.from_matching:
			return
		if self.ignored:
			self.stock_item = None
			self.match_status = "Ignored"
			self.match_method = None
			self.match_note = _("Marked as not stock.")
			return
		before = self.get_doc_before_save()
		was = before.stock_item if before else None
		if self.stock_item and self.stock_item != was:
			# Linked by hand: only to the same product (style, colour, size).
			check_link(self, self.stock_item)
			self.match_status = "Linked"
			self.match_method = "Manual"
			self.match_note = None
		elif was and not self.stock_item:
			self.match_status = "No Matching Item"
			self.match_method = None
			self.match_note = _("Unlinked by hand. Matching links it again where a rule fits.")
