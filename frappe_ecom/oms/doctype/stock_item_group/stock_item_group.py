# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ecom.item_matching import group_stats, match_all, refresh_item_flags


class StockItemGroup(Document):
	def validate(self):
		self.style_code = (self.style_code or "").strip().upper()
		if not self.group_name:
			self.group_name = self.style_code
		if self.flags.from_matching:
			return
		for field, seen_in, label in (
			("shopify_colour", self.shopify_colours, _("Shopify colour")),
			("word_colour", self.word_colours, _("SKU colour word")),
		):
			seen = set((seen_in or "").splitlines())
			given = {}
			for row in self.colours:
				value = (row.get(field) or "").strip().upper() or None
				row.set(field, value)
				if not value:
					continue
				if seen and value not in seen:
					frappe.throw(
						_("{0} is not a {1} of style {2}. Its own: {3}").format(
							value, label, self.style_code, ", ".join(sorted(seen))
						)
					)
				# One colour name is one colour code: never two.
				if value in given:
					frappe.throw(
						_("{0} is given to both {1} and {2}.").format(value, given[value], row.colour_code)
					)
				given[value] = row.colour_code

	def on_update(self):
		if self.flags.from_matching:
			return
		# The colour map changed: link this style's Shopify listings again.
		match_all({self.name}, refresh=False)
		self.db_set(group_stats(self.name, self.colours), update_modified=False)
		refresh_item_flags()
