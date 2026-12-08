# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from frappe_ecom.order_sync import MARKETPLACES


class MarketplaceOrderSync(Document):
	def onload(self):
		self.add_missing_channels()

	def validate(self):
		self.add_missing_channels()
		if not 1 <= (self.recent_days or 0) <= 60:
			frappe.throw(_("Recent Sync: Days must be between 1 and 60."))
		if not 1 <= (self.recheck_days or 0) <= 60:
			frappe.throw(_("Daily Re-check: Days must be between 1 and 60."))
		seen = set()
		for row in self.channels:
			if row.marketplace in seen:
				frappe.throw(_("{0} is listed twice.").format(row.marketplace))
			seen.add(row.marketplace)

	def before_save(self):
		if not self.import_from_date:
			self.import_from_date = frappe.utils.add_years(frappe.utils.today(), -2)

	def add_missing_channels(self):
		listed = {row.marketplace for row in self.channels}
		for label in MARKETPLACES.values():
			if label not in listed:
				self.append("channels", {"marketplace": label, "enabled": 1})
