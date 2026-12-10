import frappe, json
def run():
    rows = frappe.get_all("Marketplace Listing", filters={"active":1, "style_code":("is","set")},
        fields=["marketplace","style_code","colour","marketplace_colour","match_status","sku","title"])
    amazon, shopify, words = {}, {}, {}
    for r in rows:
        if r.marketplace=="Amazon" and r.match_status=="Linked" and r.marketplace_colour:
            amazon.setdefault(r.style_code,{}).setdefault(r.colour,set()).add(r.marketplace_colour.strip().upper())
        elif r.marketplace=="Shopify":
            shopify.setdefault(r.style_code,set()).add(r.colour)
        elif r.match_status=="Needs Colour Mapping":
            words.setdefault(r.style_code,set()).add(r.colour)
    codes = {s: {c: sorted(w) for c, w in d.items()} for s, d in amazon.items()}
    res = {"word": {}, "shopify": {}, "left": {}, "multi_word_codes": {s:v for s,d in codes.items() for c,v in d.items() if len(v)>1}}
    for s, ws in words.items():
        for w in ws:
            hit = [c for c, v in codes.get(s,{}).items() if w in v]
            res["word"].setdefault(s,{})[w] = hit
    for s, names in shopify.items():
        cs = codes.get(s, {})
        got = {}
        for n in names:
            tokens = set(n.replace("/", " ").replace("&"," ").split())
            hit = [c for c, v in cs.items() if any(set(x.split()) <= tokens for x in v)]
            if len(hit)==1: got[n]=hit[0]
        # elimination
        free_n = [n for n in names if n not in got]; free_c = [c for c in cs if c not in got.values()]
        if len(free_n)==1 and len(free_c)==1 and len(names)==len(cs):
            got[free_n[0]] = free_c[0]; res["left"][s]=1
        res["shopify"][s] = {"codes": {c: cs[c] for c in cs}, "mapped": got, "open_names": sorted(n for n in names if n not in got), "open_codes": sorted(c for c in cs if c not in got.values())}
    return res
