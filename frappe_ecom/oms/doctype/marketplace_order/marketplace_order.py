# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

import hashlib
import re

from frappe.model.document import Document

# Frappe document names hold at most 140 characters.
MAX_NAME = 140


def order_name(marketplace: str | None, seller_id: str | None, order_id: str | None) -> str:
	"""AMAZON-A20Z5SWVBVGY72-171-5945215-2998703, SHOPIFY-4967a2-2-1001,
	FLIPKART-<seller>-OD123...: marketplace, seller ID and order ID. Without a
	seller ID: AMAZON-171-5945215-2998703.

	Characters a name cannot hold become "-". When that changed anything, or
	the name is too long, a short fingerprint of the original IDs is added, so
	"A/B" and "A-B" (or two long IDs that start alike) never share a name."""

	def safe(text):
		return re.sub(r"[^A-Za-z0-9_.-]+", "-", text or "").strip("-")

	raw = [(marketplace or "").upper(), (seller_id or "").strip(), (order_id or "").strip()]
	parts = [raw[0], safe(raw[1]), safe(raw[2])]
	name = "-".join(part for part in parts if part)
	if parts[1:] == raw[1:] and len(name) <= MAX_NAME:
		return name
	tag = hashlib.sha256("\x1f".join(raw).encode()).hexdigest()[:8]
	return f"{name[: MAX_NAME - len(tag) - 1]}-{tag}"


class MarketplaceOrder(Document):
	def autoname(self):
		self.name = order_name(self.marketplace, self.seller_id, self.order_id)
