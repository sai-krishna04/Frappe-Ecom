# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from frappe_ecom import item_matching as m

STYLE = "T9M98"  # a style that does not exist in real data


class TestItemMatching(IntegrationTestCase):
	def setUp(self):
		# Nothing done here may stay in the site: commits are switched off,
		# so every test is rolled back.
		self.enterContext(patch.object(frappe.db, "commit"))
		# Each test starts from the same state: what one test made is undone
		# before the next.
		frappe.db.savepoint("item_matching_test")
		self.addCleanup(frappe.db.rollback, save_point="item_matching_test")
		self.sellers = {}
		for marketplace in ("Amazon", "Flipkart", "Shopify"):
			seller = frappe.get_doc(
				{"doctype": "Marketplace Seller", "marketplace": marketplace, "seller_id": f"TEST{marketplace}"}
			).insert(ignore_permissions=True)
			self.sellers[marketplace] = seller.name

	def listing(self, marketplace, sku, title=None, key=None):
		doc = frappe.get_doc(
			{
				"doctype": "Marketplace Listing",
				"seller": self.sellers[marketplace],
				"listing_key": key or sku,
				"sku": sku,
				"title": title,
			}
		)
		doc.flags.from_matching = True
		return doc.insert(ignore_permissions=True).name

	def get(self, name):
		return frappe.db.get_value(
			"Marketplace Listing", name, ["stock_item", "match_status", "match_method"], as_dict=True
		)

	def build(self):
		names = {
			"a_gn_m": self.listing("Amazon", f"NMTS-{STYLE}-GN1-M"),
			"a_gn_l": self.listing("Amazon", f"NMTS-{STYLE}-GN1-L"),
			"a_bk_m": self.listing("Amazon", f"NMTS-{STYLE}-BK1-M"),
			"f_gn_m": self.listing("Flipkart", f"NMTS-{STYLE}-GN1-M"),
			"s_gn_m": self.listing("Shopify", "SKU-X-1-M", f"{STYLE} - Test Tee - COOL MATCHA / M", "1"),
			"s_gn_l": self.listing("Shopify", "SKU-X-1-L", f"{STYLE} - Test Tee - COOL MATCHA / L", "2"),
			"s_bk_m": self.listing("Shopify", "SKU-X-2-M", f"{STYLE} - Test Tee - MOONLESS NIGHT / M", "3"),
			"s_gn_xl": self.listing("Shopify", "SKU-X-1-XL", f"{STYLE} - Test Tee - COOL MATCHA / XL", "4"),
		}
		m.match_all({STYLE})
		return names

	def map_colours(self, **pairs):
		group = frappe.get_doc("Stock Item Group", STYLE)
		for row in group.colours:
			if row.colour_code in pairs:
				row.shopify_colour = pairs[row.colour_code]
		group.save()

	def test_codes_are_read(self):
		self.assertEqual(
			m.parse_master_sku("NMTS-T3M02-GN1-2XL"),
			{"kind": "master", "style": "T3M02", "colour": "GN1", "size": "2XL", "combo": False},
		)
		self.assertEqual(
			m.parse_master_sku("11109_White_95_Combo"),
			{"kind": "master", "style": "11109", "colour": "WHITE", "size": "95", "combo": True},
		)
		self.assertIsNone(m.parse_master_sku("92zonelife"))
		self.assertEqual(m.parse_master_sku("T3M08_Green_M")["kind"], "word")
		self.assertEqual(m.parse_master_sku("NMTS-T3M02")["kind"], "parent")
		self.assertEqual(m.parse_master_sku("NMTG-T3M31-DB1")["kind"], "parent")
		self.assertEqual(m.parse_master_sku("Parent_Tshirt_girls_26")["kind"], "parent")
		self.assertEqual(m.parse_master_sku("56406_Girls_Beige_50")["colour"], "GIRLS BEIGE")
		self.assertEqual(
			m.parse_shopify("T3M07 - Youth Crew Neck Tee - MOONLIGHT NAVY / L", "SKU-YCT-7-MNavy-L"),
			{"kind": "shopify", "style": "T3M07", "colour": "MOONLIGHT NAVY", "size": "L"},
		)
		# The style in the SKU when the name has none.
		self.assertEqual(
			m.parse_shopify("Men's Nylon Tights - MOONLESS NIGHT / XXL", "T3M31-MN-XXL")["style"], "T3M31"
		)
		self.assertEqual(m.norm_size("xxl"), "2XL")
		self.assertEqual(m.suggested_code("DUSK ORANGE", ["OR1", "BK1"]), "OR1")
		self.assertIsNone(m.suggested_code("COOL MATCHA", ["GN1", "BK1"]))

	def test_amazon_and_flipkart_share_one_item_and_shopify_never_splits_off(self):
		n = self.build()
		item = f"NMTS-{STYLE}-GN1-M"
		self.assertEqual(self.get(n["a_gn_m"]).stock_item, item)
		self.assertEqual(self.get(n["f_gn_m"]).stock_item, item)
		# Shopify waits for the colour map: it makes no item of its own.
		self.assertEqual(self.get(n["s_gn_m"]).match_status, "Needs Colour Mapping")
		self.assertIsNone(self.get(n["s_gn_m"]).stock_item)
		self.assertEqual(frappe.db.count("Stock Item", {"item_group": STYLE}), 3)
		self.assertEqual(frappe.db.get_value("Stock Item Group", STYLE, "matching_status"), "Incomplete")

		self.map_colours(GN1="COOL MATCHA", BK1="MOONLESS NIGHT")
		self.assertEqual(self.get(n["s_gn_m"]).stock_item, item)
		self.assertEqual(self.get(n["s_gn_l"]).stock_item, f"NMTS-{STYLE}-GN1-L")
		self.assertEqual(self.get(n["s_bk_m"]).stock_item, f"NMTS-{STYLE}-BK1-M")
		# A size only on Shopify: no item yet, and still not split off.
		self.assertEqual(self.get(n["s_gn_xl"]).match_status, "No Matching Item")
		self.assertEqual(frappe.db.count("Stock Item", {"item_group": STYLE}), 3)

		new = m.create_item_from_listing(n["s_gn_xl"])
		self.assertEqual(
			frappe.db.get_value("Stock Item", new, ["item_group", "colour_code", "size"]), (STYLE, "GN1", "XL")
		)
		group = frappe.get_doc("Stock Item Group", STYLE)
		self.assertEqual(group.matching_status, "Complete")
		self.assertEqual(group.listings_unlinked, 0)
		flags = frappe.db.get_value("Stock Item", item, ["on_amazon", "on_flipkart", "on_shopify"])
		self.assertEqual(flags, (1, 1, 1))

	def test_a_second_sku_for_the_same_product_joins_its_item(self):
		self.build()
		other = self.listing("Amazon", f"NMTP-{STYLE}-GN1-M")
		m.match_all({STYLE})
		self.assertEqual(self.get(other).stock_item, f"NMTS-{STYLE}-GN1-M")
		self.assertFalse(frappe.db.exists("Stock Item", f"NMTP-{STYLE}-GN1-M"))
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "Stock Item",
					"item_code": "ANOTHER-CODE",
					"item_name": "Same product",
					"item_group": STYLE,
					"colour_code": "GN1",
					"size": "M",
				}
			).insert()

	def test_links_to_another_product_are_refused(self):
		n = self.build()
		self.map_colours(GN1="COOL MATCHA", BK1="MOONLESS NIGHT")
		listing = frappe.get_doc("Marketplace Listing", n["s_gn_m"])
		listing.stock_item = f"NMTS-{STYLE}-BK1-M"  # another colour
		with self.assertRaises(frappe.ValidationError):
			listing.save()
		listing.reload()
		listing.stock_item = f"NMTS-{STYLE}-GN1-L"  # another size
		with self.assertRaises(frappe.ValidationError):
			listing.save()
		# A Shopify listing whose item exists cannot get an item of its own.
		frappe.db.set_value("Marketplace Listing", n["s_gn_m"], "stock_item", None)
		with self.assertRaises(frappe.ValidationError):
			m.create_item_from_listing(n["s_gn_m"])

	def test_one_shopify_colour_is_one_colour_code(self):
		self.build()
		with self.assertRaises(frappe.ValidationError):
			self.map_colours(GN1="COOL MATCHA", BK1="COOL MATCHA")
		with self.assertRaises(frappe.ValidationError):
			self.map_colours(GN1="NOT A COLOUR OF THIS STYLE")

	def test_colour_word_skus_and_parents_never_become_items_of_their_own(self):
		n = self.build()
		word = self.listing("Flipkart", f"{STYLE}_Green_M")
		parent = self.listing("Amazon", f"NMTS-{STYLE}")
		m.match_all({STYLE})
		self.assertEqual(self.get(word).match_status, "Needs Colour Mapping")
		self.assertEqual(self.get(parent).match_status, "Ignored")
		self.assertFalse(frappe.db.exists("Stock Item", f"{STYLE}_Green_M"))
		self.assertFalse(frappe.db.exists("Stock Item", f"NMTS-{STYLE}"))

		group = frappe.get_doc("Stock Item Group", STYLE)
		self.assertEqual(group.unmapped_word_colours, "GREEN")
		for row in group.colours:
			if row.colour_code == "GN1":
				row.word_colour = "Green"
		group.save()
		self.assertEqual(self.get(word).stock_item, f"NMTS-{STYLE}-GN1-M")
		self.assertEqual(self.get(n["a_gn_m"]).stock_item, f"NMTS-{STYLE}-GN1-M")

	def test_not_stock_listings_are_left_out(self):
		n = self.build()
		listing = frappe.get_doc("Marketplace Listing", n["a_bk_m"])
		listing.ignored = 1
		listing.save()
		self.assertEqual(self.get(n["a_bk_m"]).match_status, "Ignored")
		self.assertIsNone(self.get(n["a_bk_m"]).stock_item)
		m.match_all({STYLE})
		self.assertEqual(self.get(n["a_bk_m"]).match_status, "Ignored")

	def test_colours_are_mapped_automatically_only_without_doubt(self):
		n = self.build()
		frappe.db.set_value("Marketplace Listing", n["a_gn_m"], "marketplace_colour", "Green")
		frappe.db.set_value("Marketplace Listing", n["a_bk_m"], "marketplace_colour", "Black")
		word = self.listing("Flipkart", f"{STYLE}_Green_M")
		self.listing("Shopify", "SKU-X-9-M", f"{STYLE} - Test Tee - JET BLACK / M", "9")
		m.match_all({STYLE})
		done = m.auto_map_colours({STYLE})
		self.assertEqual(done[STYLE], {"shopify": 1, "word": 1})
		maps = m._colour_maps()[STYLE]
		self.assertEqual(maps[("word", "GREEN")], "GN1")
		self.assertEqual(maps[("shopify", "JET BLACK")], "BK1")
		# COOL MATCHA and MOONLESS NIGHT name no Amazon colour, and three
		# names for two codes rule out elimination: nothing by guess.
		self.assertNotIn(("shopify", "COOL MATCHA"), maps)
		self.assertEqual(self.get(word).stock_item, f"NMTS-{STYLE}-GN1-M")
