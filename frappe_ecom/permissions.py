"""Who may see which seller's orders.

System Managers (and Administrator) see every seller. Any other user sees
only the orders of the Marketplace Sellers that list them under "Users Who
Can See These Orders"; a user listed on none sees no orders at all."""

import frappe

SELLER = "Marketplace Seller"
ROLE = "Marketplace Seller User"
CACHE_KEY = "ecom_allowed_sellers"
# What a Marketplace Seller User may do with their own sellers' orders.
READ_ONLY = {"read", "select", "report", "print", "export"}


def sees_all(user: str | None = None) -> bool:
	user = user or frappe.session.user
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def allowed_sellers(user: str | None = None) -> list[dict]:
	"""The Marketplace Sellers (name, marketplace, seller_id) the user may see."""
	user = user or frappe.session.user

	def load():
		return frappe.db.sql(
			"""select s.name, s.marketplace, s.seller_id
			from `tabMarketplace Seller` s
			join `tabMarketplace Seller User` u on u.parent = s.name and u.parenttype = %s
			where u.user = %s""",
			(SELLER, user),
			as_dict=True,
		)

	return frappe.cache.hget(CACHE_KEY, user, load)


def _in_list(column: str, user: str) -> str:
	names = [s.name for s in allowed_sellers(user)]
	if not names:
		return "1=0"
	return f"{column} in ({', '.join(frappe.db.escape(n) for n in names)})"


# permission_query_conditions: filters every list, report, search and count.
def order_query(user: str | None = None) -> str:
	user = user or frappe.session.user
	return "" if sees_all(user) else _in_list("`tabMarketplace Order`.`seller`", user)


def seller_query(user: str | None = None) -> str:
	user = user or frappe.session.user
	return "" if sees_all(user) else _in_list("`tabMarketplace Seller`.`name`", user)


# has_permission: checked when one document is opened, printed or exported.
def order_has_permission(doc, ptype=None, user=None) -> bool:
	user = user or frappe.session.user
	if sees_all(user):
		return True
	return (ptype or "read") in READ_ONLY and doc.seller in {s.name for s in allowed_sellers(user)}


def seller_has_permission(doc, ptype=None, user=None) -> bool:
	user = user or frappe.session.user
	if sees_all(user):
		return True
	return (ptype or "read") in READ_ONLY and doc.name in {s.name for s in allowed_sellers(user)}


def clear_cache(doc=None, method=None):
	"""Forget every user's allowed sellers (after a seller, its users or a
	user changed)."""
	frappe.cache.delete_key(CACHE_KEY)


def ensure_role():
	"""Create the Marketplace Seller User role (after install / migrate)."""
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert(ignore_permissions=True)
