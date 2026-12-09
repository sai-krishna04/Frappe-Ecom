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
		self.keep_live_status()
		if not self.import_from_date:
			self.import_from_date = frappe.utils.add_years(frappe.utils.today(), -2)

	def add_missing_channels(self):
		listed = {row.marketplace for row in self.channels}
		for label in MARKETPLACES.values():
			if label not in listed:
				self.append("channels", {"marketplace": label, "enabled": 1})

	# Written by the background sync and import while this form may be open:
	# saving the form must not put back the older values it was loaded with.
	LIVE_FIELDS = (
		"last_sync_at",
		"last_full_sync_at",
		"last_status",
		"last_result",
		"last_error",
		"import_status",
		"imported_until",
		"import_result",
	)

	def keep_live_status(self):
		names = [row.name for row in self.channels if not row.is_new()]
		if not names:
			return
		stored = {
			row.name: row
			for row in frappe.get_all(
				"Marketplace Sync Channel",
				filters={"name": ["in", names]},
				fields=["name", *self.LIVE_FIELDS],
			)
		}
		for row in self.channels:
			if row.name in stored:
				for field in self.LIVE_FIELDS:
					row.set(field, stored[row.name][field])
