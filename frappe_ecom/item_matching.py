# Copyright (c) 2026, Sai Krishna and contributors
# For license information, please see license.txt

"""Linking every marketplace listing to the one Stock Item it is.

Item names differ on every marketplace, and no barcode is shared, so items
are linked by what the codes do share:

- Amazon and Flipkart use the same SKUs, e.g. NMTS-T3M02-GN1-2XL
  (prefix - style - colour code - size) or 11223_Black_L (style_colour_size).
  Each such SKU is a Stock Item (its master SKU); a listing with that SKU on
  either marketplace links to it.
- Some Flipkart (and Amazon) SKUs write the colour as a word instead:
  T3M08_Green_M. Like Shopify, these go through the style's colour map
  ("SKU colour word" GREEN = GN1), never into an item of their own.
- Amazon's variation parents (NMTS-T3M02: the family, not a product) are
  ignored.
- Shopify names the variant "T3M02 - Youth Crew Neck Tee - COOL MATCHA / 2XL":
  style, Shopify colour name, size. The style's colour map (Stock Item Group)
  says which colour code each Shopify colour is; style + colour code + size
  then names exactly one Stock Item.

Nothing is ever split off. The rules:

1. One Stock Item per style + colour + size: a second SKU for the same
   product links to the existing item instead of becoming another.
2. A Shopify listing never creates an item by itself while its style
   exists: it links, or waits as "Needs Colour Mapping" / "No Matching Item".
3. A listing can only be linked (also by hand) to an item of its own style
   and size, and of the colour its style's colour map gives it.
4. Every listing that is not linked carries a status saying why, and each
   style is "Incomplete" until all its listings are linked.
"""

import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, now_datetime, today

from frappe_ecom import middleware_client

LISTING = "Marketplace Listing"
ITEM = "Stock Item"
GROUP = "Stock Item Group"
SELLER = "Marketplace Seller"

# T3M02, T3W04: the 92 range's style codes.
STYLE = re.compile(r"T\d[MW]\d{2,3}", re.IGNORECASE)

# Sizes written differently on different marketplaces.
SIZE_ALIASES = {"XXL": "2XL", "XXXL": "3XL", "XXXXL": "4XL", "XXXXXL": "5XL"}

# Colour codes and the plain colour they stand for, only to suggest a
# Shopify colour (never applied without the user saving it).
COLOUR_WORDS = {
	"BK": "BLACK",
	"BL": "BLUE",
	"BE": "BEIGE",
	"DB": "BLUE",
	"DG": "GREEN",
	"GM": "GREY",
	"GN": "GREEN",
	"GR": "GREY",
	"MR": "MAROON",
	"NV": "NAVY",
	"OR": "ORANGE",
	"PE": "PEACH",
	"PK": "PINK",
	"PP": "PURPLE",
	"RE": "RED",
	"TL": "TEAL",
	"WH": "WHITE",
	"YE": "YELLOW",
}

# Statuses that count as done.
LINKED = "Linked"
IGNORED = "Ignored"
DONE = (LINKED, IGNORED)


# ---------------------------------------------------------------------------
# Reading the codes
# ---------------------------------------------------------------------------


def norm_size(size: str | None) -> str | None:
	size = (size or "").strip().upper()
	return SIZE_ALIASES.get(size, size) or None


def parse_master_sku(sku: str | None) -> dict | None:
	"""Style, colour and size from an Amazon / Flipkart SKU, or None. `kind`:

	master  NMTS-T3M02-GN1-2XL   -> T3M02, GN1, 2XL (colour code)
	        11223_Black_L        -> 11223, BLACK, L (a range named in words)
	        56406_Girls_Beige_50 -> 56406, GIRLS BEIGE, 50
	        11109_White_95_Combo -> 11109, WHITE, 95, combo
	word    T3M08_Green_M        -> T3M08, GREEN, M: a coded style with the
	                                colour as a word (see the colour map)
	parent  NMTS-T3M02, NMTG-T3M31-DB1, Parent_Tshirt_girls_26: an Amazon
	        variation family"""
	sku = (sku or "").strip()
	if sku.lower().startswith("parent_"):
		return {"kind": "parent", "style": None, "colour": None, "size": None, "combo": False}
	parts = sku.split("-")
	if len(parts) >= 2 and STYLE.fullmatch(parts[1]):
		if len(parts) < 4:
			return {"kind": "parent", "style": parts[1].upper(), "colour": None, "size": None, "combo": False}
		return {
			"kind": "master",
			"style": parts[1].upper(),
			"colour": parts[2].upper(),
			"size": norm_size(parts[-1]),
			"combo": False,
		}
	parts = sku.split("_")
	combo = len(parts) >= 2 and parts[-1].lower() == "combo"
	if combo:
		parts = parts[:-1]
	if len(parts) >= 3 and all(parts):
		colour = " ".join(parts[1:-1]).upper()
		if STYLE.fullmatch(parts[0]):
			return {
				"kind": "word",
				"style": parts[0].upper(),
				"colour": colour,
				"size": norm_size(parts[-1]),
				"combo": combo,
			}
		if parts[0].isdigit():
			return {
				"kind": "master",
				"style": parts[0],
				"colour": colour,
				"size": norm_size(parts[-1]),
				"combo": combo,
			}
	return None


def parse_shopify(title: str | None, sku: str | None) -> dict | None:
	"""Style, Shopify colour name and size from a Shopify variant, or None.

	"T3M07 - Youth Crew Neck Tee - MOONLIGHT NAVY / L" -> T3M07, MOONLIGHT NAVY, L
	The style may instead be in the SKU (T3M31-MN-L)."""
	title = (title or "").strip()
	if " / " not in title:
		return None
	left, size = title.rsplit(" / ", 1)
	segments = [s.strip() for s in left.split(" - ")]
	if len(segments) < 2:
		return None
	match = STYLE.match(segments[0]) or STYLE.search(sku or "")
	if not match:
		return None
	return {
		"kind": "shopify",
		"style": match.group(0).upper(),
		"colour": segments[-1].upper(),
		"size": norm_size(size),
	}


def parse(listing) -> dict | None:
	if listing.marketplace == "Shopify":
		return parse_shopify(listing.title, listing.sku)
	return parse_master_sku(listing.sku)


def suggested_code(shopify_colour: str, codes: list[str]) -> str | None:
	"""The one colour code whose plain colour is in the Shopify name, if
	exactly one is ("DUSK ORANGE" -> OR1)."""
	words = set(re.split(r"[^A-Z]+", shopify_colour.upper()))
	found = [code for code in codes if COLOUR_WORDS.get(code[:2].upper()) in words]
	return found[0] if len(found) == 1 else None


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def match_all(styles: set[str] | None = None, refresh: bool = True) -> dict:
	"""Link every active listing (or those of `styles`) to its Stock Item.
	Listings linked by hand are kept (and checked). Returns counts."""
	filters = {"active": 1}
	listings = frappe.get_all(
		LISTING,
		filters=filters,
		fields=[
			"name",
			"marketplace",
			"sku",
			"title",
			"stock_item",
			"match_method",
			"match_status",
			"match_note",
			"ignored",
			"style_code",
			"colour",
			"size",
		],
		order_by="marketplace asc, sku asc",
	)
	counts = {}

	def wanted(parsed):
		return styles is None or (parsed and parsed["style"] in styles)

	def count(result):
		counts[result] = counts.get(result, 0) + 1

	# 1. Master SKUs (Amazon, Flipkart): each is a Stock Item.
	later = []
	for listing in listings:
		parsed = parse(listing)
		if not wanted(parsed):
			continue
		if listing.ignored:
			count(_set(listing, None, IGNORED, None, _("Marked as not stock.")))
		elif parsed and parsed["kind"] == "parent":
			count(_set(listing, None, IGNORED, None, _("A variation parent (the family), not a product.")))
		elif listing.marketplace == "Shopify" or (parsed and parsed["kind"] == "word"):
			later.append((listing, parsed))
		else:
			count(_match_master(listing, parsed))

	# 2. Shopify and colour-word SKUs: by style, colour map and size.
	maps = _colour_maps()
	for listing, parsed in later:
		count(_match_by_map(listing, parsed, maps))

	if refresh:
		refresh_groups(styles)
	return counts


def _match_master(listing, parsed) -> str:
	if listing.match_method == "Manual" and listing.stock_item:
		return _keep_manual(listing)
	if not parsed:
		# Not in a known scheme: its SKU is still a master item of its own,
		# outside any style (it cannot be confused with another product).
		item = _ensure_item(listing.sku, None, listing.title)
		return _set(listing, item, LINKED, "SKU", _("SKU not in a known scheme: no style."))
	_ensure_group(parsed["style"])
	item = _ensure_item(listing.sku, parsed, listing.title)
	note = None
	if item != listing.sku:
		note = _("Same style, colour and size as {0}: linked to it.").format(item)
	return _set(listing, item, LINKED, "SKU", note)


def _match_by_map(listing, parsed, maps) -> str:
	if listing.match_method == "Manual" and listing.stock_item:
		return _keep_manual(listing)
	if not parsed:
		return _set(listing, None, "Not Recognised", None, _("No style, colour and size in its name."))
	style = parsed["style"]
	if not frappe.db.exists(GROUP, style):
		return _set(
			listing, None, "Unknown Style", None, _("Style {0} is not on Amazon or Flipkart.").format(style)
		)
	code = maps.get(style, {}).get((parsed["kind"], parsed["colour"]))
	if not code:
		column = _("Shopify Colour") if parsed["kind"] == "shopify" else _("SKU Colour Word")
		return _set(
			listing,
			None,
			"Needs Colour Mapping",
			None,
			_("In style {0}, give {1} a colour code (column {2}).").format(style, parsed["colour"], column),
		)
	items = _items_of(style, code, parsed["size"])
	if len(items) == 1:
		return _set(listing, items[0], LINKED, "Style, Colour and Size")
	if not items:
		return _set(
			listing,
			None,
			"No Matching Item",
			None,
			_("No item {0} {1} size {2}: create it from this listing, or link one.").format(
				style, code, parsed["size"]
			),
		)
	return _set(listing, None, "Conflict", None, _("Several items fit: {0}").format(", ".join(items)))


def _keep_manual(listing) -> str:
	"""A link made by hand stays, unless it now breaks the rules (then it is
	cleared with the reason)."""
	try:
		check_link(listing, listing.stock_item)
	except frappe.ValidationError as error:
		return _set(listing, None, "Conflict", None, str(error))
	return _set(listing, listing.stock_item, LINKED, "Manual")


def _set(listing, item, status, method, note=None) -> str:
	values = {
		"stock_item": item,
		"match_status": status,
		"match_method": method,
		"match_note": note,
	}
	parsed = parse(listing)
	if parsed:
		values.update(style_code=parsed["style"], colour=parsed["colour"], size=parsed["size"])
	if any(listing.get(k) != v for k, v in values.items()):
		frappe.db.set_value(LISTING, listing.name, values, update_modified=False)
	return status


def _ensure_group(style: str):
	if not frappe.db.exists(GROUP, style):
		frappe.get_doc({"doctype": GROUP, "style_code": style, "group_name": style}).insert(
			ignore_permissions=True
		)


def _ensure_item(sku: str, parsed: dict | None, title: str | None) -> str:
	"""The Stock Item for this master SKU: itself if it exists, else an
	existing item of the same style, colour and size, else a new one."""
	if frappe.db.exists(ITEM, sku):
		return sku
	if parsed:
		same = _items_of(parsed["style"], parsed["colour"], parsed["size"])
		if same:
			return same[0]
	name = f"{parsed['style']} {parsed['colour']} {parsed['size']}" if parsed else sku
	frappe.get_doc(
		{
			"doctype": ITEM,
			"item_code": sku,
			"item_name": name,
			"item_group": parsed["style"] if parsed else None,
			"colour_code": parsed["colour"] if parsed else None,
			"size": parsed["size"] if parsed else None,
			"is_combo": 1 if parsed and parsed["combo"] else 0,
			"description": title,
		}
	).insert(ignore_permissions=True)
	return sku


def _items_of(style: str, colour: str, size: str | None) -> list[str]:
	return frappe.get_all(
		ITEM,
		filters={"item_group": style, "colour_code": colour, "size": size},
		pluck="name",
		order_by="creation asc",
	)


def _colour_maps() -> dict:
	"""{style: {("shopify", NAME) | ("word", WORD): colour code}} from every
	style's colour map."""
	rows = frappe.get_all(
		"Stock Item Group Colour",
		filters={"parenttype": GROUP},
		fields=["parent", "colour_code", "shopify_colour", "word_colour"],
	)
	maps: dict = {}
	for row in rows:
		for kind, name in (("shopify", row.shopify_colour), ("word", row.word_colour)):
			if name and name.strip():
				maps.setdefault(row.parent, {})[(kind, name.strip().upper())] = row.colour_code
	return maps


def check_link(listing, item_name: str):
	"""Refuse a link that would put a listing on another product: the item
	must be of the listing's style and size, and (Shopify) of the colour code
	its style's colour map gives it. `listing` needs marketplace, sku, title."""
	item = frappe.db.get_value(ITEM, item_name, ["item_group", "colour_code", "size"], as_dict=True)
	if not item:
		frappe.throw(_("Stock Item {0} does not exist.").format(item_name))
	parsed = parse(listing)
	if not parsed:
		return
	if item.item_group and parsed["style"] != item.item_group:
		frappe.throw(
			_("This listing is style {0}; {1} is style {2}.").format(parsed["style"], item_name, item.item_group)
		)
	if item.size and parsed["size"] and parsed["size"] != norm_size(item.size):
		frappe.throw(
			_("This listing is size {0}; {1} is size {2}.").format(parsed["size"], item_name, item.size)
		)
	if parsed["kind"] == "parent":
		frappe.throw(_("A variation parent is not a product: it cannot be linked."))
	if parsed["kind"] in ("shopify", "word"):
		code = _colour_maps().get(parsed["style"], {}).get((parsed["kind"], parsed["colour"]))
		if code and item.colour_code and code != item.colour_code:
			frappe.throw(
				_("In style {0}, {1} is colour {2}; {3} is colour {4}.").format(
					parsed["style"], parsed["colour"], code, item_name, item.colour_code
				)
			)
	elif item.colour_code and parsed["colour"] != item.colour_code:
		frappe.throw(
			_("This listing is colour {0}; {1} is colour {2}.").format(
				parsed["colour"], item_name, item.colour_code
			)
		)


# ---------------------------------------------------------------------------
# Styles: counts, colours and status
# ---------------------------------------------------------------------------


def refresh_groups(styles: set[str] | None = None):
	"""Each style's colour map rows, Shopify colours, counts and status, and
	each item's "on Amazon / Flipkart / Shopify" flags."""
	names = sorted(styles) if styles is not None else frappe.get_all(GROUP, pluck="name")
	for style in names:
		if frappe.db.exists(GROUP, style):
			refresh_group(style)
	refresh_item_flags()


def group_stats(style: str, colours) -> dict:
	"""A style's Shopify colours, counts and status."""
	listings = frappe.get_all(
		LISTING,
		filters={"style_code": style, "active": 1},
		fields=["marketplace", "sku", "title", "colour", "match_status"],
	)
	shopify, words = set(), set()
	for listing in listings:
		parsed = parse(listing)
		if parsed and parsed["kind"] == "shopify":
			shopify.add(parsed["colour"])
		elif parsed and parsed["kind"] == "word":
			words.add(parsed["colour"])
	mapped_shopify = {(row.shopify_colour or "").strip().upper() for row in colours}
	mapped_words = {(row.word_colour or "").strip().upper() for row in colours}
	unlinked = sum(1 for listing in listings if listing.match_status not in DONE)
	return {
		"shopify_colours": "\n".join(sorted(shopify)),
		"unmapped_shopify_colours": "\n".join(sorted(shopify - mapped_shopify)),
		"word_colours": "\n".join(sorted(words)),
		"unmapped_word_colours": "\n".join(sorted(words - mapped_words)),
		"items_count": frappe.db.count(ITEM, {"item_group": style}),
		"listings_linked": sum(1 for listing in listings if listing.match_status == LINKED),
		"listings_unlinked": unlinked,
		"matching_status": "Complete" if not unlinked else "Incomplete",
	}


def refresh_group(style: str):
	group = frappe.get_doc(GROUP, style)
	codes = sorted(set(frappe.get_all(ITEM, filters={"item_group": style}, pluck="colour_code")) - {None, ""})
	known = {row.colour_code for row in group.colours}
	for code in codes:
		if code not in known:
			group.append("colours", {"colour_code": code})
	for row in group.colours:
		row.items = frappe.db.count(ITEM, {"item_group": style, "colour_code": row.colour_code})

	group.update(group_stats(style, group.colours))
	group.flags.from_matching = True
	group.save(ignore_permissions=True)


def refresh_item_flags():
	rows = frappe.db.sql(
		"""select stock_item, marketplace from `tabMarketplace Listing`
		where active = 1 and stock_item is not null group by stock_item, marketplace""",
		as_dict=True,
	)
	on = {}
	for row in rows:
		on.setdefault(row.stock_item, set()).add(row.marketplace)
	for name, amazon, flipkart, shopify in frappe.get_all(
		ITEM, fields=["name", "on_amazon", "on_flipkart", "on_shopify"], as_list=True
	):
		where = on.get(name, set())
		new = (int("Amazon" in where), int("Flipkart" in where), int("Shopify" in where))
		if new != (amazon, flipkart, shopify):
			frappe.db.set_value(
				ITEM,
				name,
				{"on_amazon": new[0], "on_flipkart": new[1], "on_shopify": new[2]},
				update_modified=False,
			)


# ---------------------------------------------------------------------------
# Loading listings from the marketplaces
# ---------------------------------------------------------------------------


@frappe.whitelist()
def load_listings_now():
	"""The "Load Listings" button: queue the load and the matching."""
	frappe.only_for("System Manager")
	frappe.enqueue(
		"frappe_ecom.item_matching.load_listings",
		queue="long",
		timeout=3600,
		job_id="frappe_ecom:load_listings",
		deduplicate=True,
		user=frappe.session.user,
	)
	return _("Loading the listings of every seller. This takes a few minutes; you will see a message when done.")


@frappe.whitelist()
def match_now():
	"""The "Match Again" button: match without loading (fast)."""
	frappe.only_for("System Manager")
	counts = match_all()
	return counts


def load_listings(user: str | None = None):
	"""Read every listing of every seller from the marketplaces, store them,
	then match them all."""
	summary = []
	sellers = frappe.get_all(SELLER, fields=["name", "marketplace", "seller_id"], order_by="marketplace asc")
	# Amazon and Shopify first: their SKUs tell which SKUs to ask Flipkart for.
	for seller in sorted(sellers, key=lambda s: s.marketplace == "Flipkart"):
		try:
			if seller.marketplace == "Flipkart":
				found, missing = _load_flipkart(seller)
			else:
				found, missing = _load_all_pages(seller)
			summary.append(_("{0}: {1} listings ({2} no longer there)").format(seller.name, found, missing))
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Load listings failed: {seller.name}")
			summary.append(_("{0}: failed, see the Error Log").format(seller.name))
		frappe.db.commit()
	match_all()
	auto_map_colours()
	counts = match_all()
	frappe.db.commit()
	summary.append(_("Matching: {0}").format(", ".join(f"{v} {k}" for k, v in sorted(counts.items()))))
	if user:
		frappe.publish_realtime("msgprint", "<br>".join(summary), user=user)
	return summary


def _load_all_pages(seller) -> tuple[int, int]:
	"""Every listing of an Amazon seller or Shopify store, page after page."""
	seen, page = set(), None
	while True:
		answer = middleware_client.fetch_stock(seller.marketplace, seller.seller_id, page=page)
		for item in answer.get("items") or []:
			seen.add(_store(seller, item))
		if answer.get("complete") or not answer.get("next_page"):
			break
		page = answer["next_page"]
	return len(seen), _deactivate_missing(seller, seen)


def _load_flipkart(seller) -> tuple[int, int]:
	"""Flipkart only answers by SKU: ask for every SKU known anywhere (the
	Amazon listings, Flipkart's own listings and recent orders)."""
	skus = set(frappe.get_all(LISTING, filters={"marketplace": ("in", ("Amazon", "Flipkart"))}, pluck="sku"))
	skus |= set(
		frappe.db.sql_list(
			"""select distinct i.sku from `tabMarketplace Order Item` i
			join `tabMarketplace Order` o on o.name = i.parent
			where o.marketplace = 'Flipkart' and ifnull(i.sku, '') != ''"""
		)
	)
	skus |= _recent_order_skus(seller)
	skus = sorted(s for s in skus if s and "," not in s)
	seen, asked_missing = set(), set()
	for start in range(0, len(skus), 100):
		answer = middleware_client.fetch_stock("flipkart", seller.seller_id, skus=skus[start : start + 100])
		for item in answer.get("items") or []:
			seen.add(_store(seller, item))
		asked_missing.update(answer.get("not_found") or [])
	# Only listings Flipkart said it does not have are switched off.
	gone = frappe.get_all(
		LISTING,
		filters={"seller": seller.name, "active": 1, "listing_key": ("in", list(asked_missing) or [""])},
		pluck="name",
	)
	for name in gone:
		frappe.db.set_value(LISTING, name, "active", 0, update_modified=False)
	return len(seen), len(gone)


def _recent_order_skus(seller) -> set[str]:
	"""SKUs of the last 60 days' Flipkart orders, from the middleware."""
	try:
		answer = middleware_client.fetch_orders(
			"flipkart", add_days(today(), -59), today(), seller_id=seller.seller_id
		)["response"]
	except Exception:
		frappe.clear_last_message()
		return set()
	return {
		item.get("sku")
		for order in answer.get("orders") or []
		for item in order.get("items") or []
		if item.get("sku")
	}


def _store(seller, item: dict) -> str:
	"""Create or update one listing; returns its name."""
	if seller.marketplace == "Shopify":
		key = str(item.get("listing_id") or "").rsplit("/", 1)[-1]
	else:
		key = item.get("sku")
	name = f"{seller.name}:{key}"
	values = {
		"sku": item.get("sku"),
		"title": (item.get("title") or "")[:500],
		"marketplace_colour": (item.get("colour") or "").strip()[:140] or None,
		"image_url": (item.get("image") or "")[:1000] or None,
		"product_id": item.get("product_id"),
		"listing_id": item.get("listing_id"),
		"inventory_item_id": item.get("inventory_item_id"),
		"listing_status": (item.get("status") or "")[:140],
		"active": 1,
		"last_loaded_at": now_datetime(),
	}
	# Not counted by the marketplace (an untracked Shopify variant): 0.
	values["marketplace_qty"] = cint(item.get("quantity"))
	if frappe.db.exists(LISTING, name):
		frappe.db.set_value(LISTING, name, values, update_modified=False)
	else:
		doc = frappe.get_doc({"doctype": LISTING, "seller": seller.name, "listing_key": key, **values})
		doc.flags.from_matching = True
		doc.insert(ignore_permissions=True)
	return name


def _deactivate_missing(seller, seen: set[str]) -> int:
	gone = [
		name
		for name in frappe.get_all(LISTING, filters={"seller": seller.name, "active": 1}, pluck="name")
		if name not in seen
	]
	for name in gone:
		frappe.db.set_value(LISTING, name, "active", 0, update_modified=False)
	return len(gone)


# ---------------------------------------------------------------------------
# Buttons on a listing and a style
# ---------------------------------------------------------------------------


@frappe.whitelist()
def create_item_from_listing(listing: str) -> str:
	"""Make a Stock Item for a listing that has none to link to (its style,
	colour and size have no item yet). Refused when an item for that
	product exists: the listing must link to it instead."""
	frappe.only_for("System Manager")
	doc = frappe.get_doc(LISTING, listing)
	if doc.stock_item:
		frappe.throw(_("This listing is already linked to {0}.").format(doc.stock_item))
	parsed = parse(doc)
	if parsed and parsed["kind"] == "parent":
		frappe.throw(_("A variation parent is not a product."))
	if parsed and parsed["kind"] in ("shopify", "word"):
		if frappe.db.exists(GROUP, parsed["style"]):
			code = _colour_maps().get(parsed["style"], {}).get((parsed["kind"], parsed["colour"]))
			if not code:
				frappe.throw(
					_("Map {0} to a colour code in style {1} first: it may be an existing colour.").format(
						parsed["colour"], parsed["style"]
					)
				)
			parsed = {**parsed, "colour": code, "combo": False}
		else:
			parsed = {**parsed, "combo": False}
	existing = _items_of(parsed["style"], parsed["colour"], parsed["size"]) if parsed else []
	if existing:
		frappe.throw(_("{0} is already this product: link the listing to it.").format(existing[0]))
	if frappe.db.exists(ITEM, doc.sku):
		frappe.throw(_("Stock Item {0} already exists and is another product.").format(doc.sku))
	if parsed:
		_ensure_group(parsed["style"])
	item = _ensure_item(doc.sku, parsed, doc.title)
	frappe.db.set_value(
		LISTING,
		doc.name,
		{"stock_item": item, "match_status": LINKED, "match_method": "Manual", "match_note": None},
	)
	if parsed:
		refresh_group(parsed["style"])
	refresh_item_flags()
	return item


# ---------------------------------------------------------------------------
# Filling in the colour maps where the data leaves no doubt
# ---------------------------------------------------------------------------


def _words(text: str) -> set[str]:
	return set(re.split(r"[^A-Z]+", (text or "").upper())) - {""}


def auto_map_colours(styles: set[str] | None = None) -> dict:
	"""Fill empty colour map cells only where the data leaves no doubt;
	never change a cell that is filled. In each style, with Amazon's own
	colour for each code (its `color`, e.g. NMTS-T3M08-GN1-M is "Green"):

	- a SKU colour word that is that colour (GREEN -> GN1);
	- a Shopify colour whose name contains it, for exactly one code
	  ("DUSK ORANGE" -> OR1, "DARK BLUE" is not "BLUE");
	- then, if exactly one Shopify colour and one code are left and the
	  style has as many Shopify colours as codes, those two.

	Returns {style: {"shopify": n, "word": n}} for what was filled."""
	rows = frappe.get_all(
		LISTING,
		filters={"active": 1, "style_code": ("is", "set")},
		fields=["marketplace", "style_code", "sku", "title", "colour", "marketplace_colour", "match_status"],
	)
	amazon_colour: dict = {}
	names: dict = {}
	for row in rows:
		if styles is not None and row.style_code not in styles:
			continue
		parsed = parse(row)
		if not parsed:
			continue
		if row.marketplace == "Amazon" and parsed["kind"] == "master" and row.marketplace_colour:
			amazon_colour.setdefault(row.style_code, {}).setdefault(parsed["colour"], set()).add(
				row.marketplace_colour.strip().upper()
			)
		elif parsed["kind"] in ("shopify", "word"):
			names.setdefault(row.style_code, {}).setdefault(parsed["kind"], set()).add(parsed["colour"])

	done = {}
	for style, kinds in names.items():
		if not frappe.db.exists(GROUP, style):
			continue
		# A code Amazon calls by two colours is left alone.
		colours = {code: next(iter(v)) for code, v in amazon_colour.get(style, {}).items() if len(v) == 1}
		group = frappe.get_doc(GROUP, style)
		rows_by_code = {row.colour_code: row for row in group.colours}
		filled = {"shopify": 0, "word": 0}
		for kind, field in (("word", "word_colour"), ("shopify", "shopify_colour")):
			taken = {(row.get(field) or "").upper() for row in group.colours}
			for name in sorted(kinds.get(kind, ())):
				if name in taken:
					continue
				if kind == "word":
					hits = [code for code, colour in colours.items() if colour == name]
				else:
					hits = [code for code, colour in colours.items() if _words(colour) <= _words(name)]
				row = rows_by_code.get(hits[0]) if len(hits) == 1 else None
				if row and not row.get(field):
					row.set(field, name)
					taken.add(name)
					filled[kind] += 1
			if kind == "shopify":
				left_names = sorted(n for n in kinds.get(kind, ()) if n not in taken)
				left_rows = [row for row in group.colours if not row.get(field)]
				if (
					len(left_names) == 1
					and len(left_rows) == 1
					and len(kinds.get(kind, ())) == len(group.colours)
				):
					left_rows[0].set(field, left_names[0])
					filled[kind] += 1
		if filled["shopify"] or filled["word"]:
			group.save(ignore_permissions=True)
			done[style] = filled
	return done


@frappe.whitelist()
def auto_map_now() -> dict:
	"""The "Map Colours Automatically" button."""
	frappe.only_for("System Manager")
	return auto_map_colours()


@frappe.whitelist()
def suggest_colours(style: str) -> dict:
	"""Suggested Shopify colour per colour code (only where one plain colour
	word clearly fits). Nothing is saved."""
	frappe.only_for("System Manager")
	group = frappe.get_doc(GROUP, style)
	codes = [row.colour_code for row in group.colours]
	suggestions = {"shopify_colour": {}, "word_colour": {}}
	for field, unmapped in (
		("shopify_colour", group.unmapped_shopify_colours),
		("word_colour", group.unmapped_word_colours),
	):
		taken = {(row.get(field) or "").upper() for row in group.colours}
		for colour in (unmapped or "").splitlines():
			code = suggested_code(colour, codes)
			if code and colour not in taken and code not in suggestions[field]:
				suggestions[field][code] = colour
	return suggestions
