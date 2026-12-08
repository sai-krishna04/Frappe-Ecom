# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now


class MarketplaceRequestLog(Document):
	@staticmethod
	def clear_old_logs(days=30):
		"""Called by Frappe's Log Settings to delete rows older than `days`."""
		table = frappe.qb.DocType("Marketplace Request Log")
		frappe.db.delete(table, filters=(table.creation < (Now() - Interval(days=days))))
