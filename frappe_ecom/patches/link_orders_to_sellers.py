"""Create a Marketplace Seller for every seller with stored orders and link
the orders to it. Until users are added to a seller, only System Managers
see its orders."""

import frappe

from frappe_ecom.order_sync import _seller


def execute():
	pairs = frappe.db.sql(
		"""select distinct marketplace, seller_id from `tabMarketplace Order`
		where ifnull(seller_id, '') != '' and ifnull(seller, '') = ''""",
		as_dict=True,
	)
	for pair in pairs:
		seller = _seller(pair.marketplace, pair.seller_id)
		frappe.db.sql(
			"""update `tabMarketplace Order` set seller = %s
			where marketplace = %s and seller_id = %s""",
			(seller, pair.marketplace, pair.seller_id),
		)
