# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ecom.item_matching import match_all, norm_size


class StockItem(Document):
	def validate(self):
		self.item_code = (self.item_code or "").strip()
		self.colour_code = (self.colour_code or "").strip().upper() or None
		self.size = norm_size(self.size)
		# One product, one item: no second item of the same style, colour and size.
		if self.item_group and self.colour_code and self.size:
			same = frappe.get_all(
				"Stock Item",
				filters={
					"item_group": self.item_group,
					"colour_code": self.colour_code,
					"size": self.size,
					"name": ("!=", self.name),
				},
				pluck="name",
			)
			if same:
				frappe.throw(
					_("{0} is already style {1}, colour {2}, size {3}: one product has one item.").format(
						same[0], self.item_group, self.colour_code, self.size
					)
				)

	def on_update(self):
		# Style, colour or size changed: the listings of the old and new style
		# are matched again, so none stays on the wrong item.
		before = self.get_doc_before_save()
		if before and any(
			before.get(field) != self.get(field) for field in ("item_group", "colour_code", "size")
		):
			match_all({s for s in (before.item_group, self.item_group) if s})
