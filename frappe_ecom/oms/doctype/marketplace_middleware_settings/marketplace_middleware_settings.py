# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import re
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.model.document import Document

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
USER_ID_PATTERN = re.compile(r"^u-[0-9]{2,}$")


class MarketplaceMiddlewareSettings(Document):
	def validate(self):
		self.validate_base_url()
		self.validate_user_id()
		if (self.timeout_seconds or 0) <= 0:
			self.timeout_seconds = 100

	def validate_base_url(self):
		self.base_url = (self.base_url or "").strip().rstrip("/")
		url = urlparse(self.base_url)
		if url.scheme not in ("http", "https") or not url.hostname:
			frappe.throw(_("Middleware URL must look like https://host:port"))
		# The API secret travels in a header, so plain HTTP is only safe on this machine.
		if url.scheme == "http" and url.hostname not in LOCAL_HOSTS:
			frappe.throw(_("Middleware URL must use HTTPS unless the middleware runs on this machine."))

	def validate_user_id(self):
		self.user_id = (self.user_id or "").strip()
		if not USER_ID_PATTERN.match(self.user_id):
			frappe.throw(_("Middleware User ID must look like u-01."))
