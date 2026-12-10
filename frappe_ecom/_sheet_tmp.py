import json, os, hashlib, re, time
import frappe, requests
from PIL import Image, ImageDraw, ImageFont
S = "/tmp/claude-1000/s/619284908138/scratchpad"
def small(url):
    if "media-amazon.com" in url:
        return re.sub(r"\.(jpg|jpeg|png)$", r"._SL300_.\1", url, flags=re.I)
    return url + ("&" if "?" in url else "?") + "width=300"
def fetch(url):
    path = os.path.join(S, "img", "b" + hashlib.sha1(url.encode()).hexdigest())
    if not os.path.exists(path):
        for a in range(4):
            try:
                r = requests.get(small(url), timeout=20); r.raise_for_status(); break
            except requests.ConnectionError:
                if a == 3: raise
                time.sleep(3)
        open(path, "wb").write(r.content)
    return Image.open(path).convert("RGB")
def tile(url, label, font, h=200):
    im = fetch(url); im = im.resize((int(im.width * h / im.height), h))
    w = max(im.width, 150)
    t = Image.new("RGB", (w, h + 34), "white"); t.paste(im, ((w - im.width)//2, 0))
    d = ImageDraw.Draw(t)
    for i, line in enumerate(label.split("\n")[:2]):
        d.text((3, h + 2 + i*16), line[:26], fill="black", font=font)
    return t
def run():
    rules = json.load(open(S + "/rules.json"))["shopify"]
    font = ImageFont.load_default(size=13)
    made = []
    for style, v in sorted(rules.items()):
        if not v["open_names"] or not v["open_codes"]: continue
        top = []
        for code in v["open_codes"]:
            u = frappe.db.get_value("Marketplace Listing", {"marketplace":"Amazon","style_code":style,"colour":code,"active":1,"image_url":("is","set")}, "image_url")
            if u: top.append(tile(u, f"AMAZON {code}\n{v['codes'][code][0]}", font))
        bottom = []
        for i, name in enumerate(v["open_names"]):
            u = frappe.db.get_value("Marketplace Listing", {"marketplace":"Shopify","style_code":style,"colour":name,"active":1}, "image_url")
            n = name.replace(" / ", "/")
            bottom.append(tile(u, f"S{i+1} {n[:22]}\n{n[22:]}", font))
        W = max(sum(t.width for t in top), sum(t.width for t in bottom)) + 10
        sheet = Image.new("RGB", (W, 2*234 + 24), (230,230,230))
        ImageDraw.Draw(sheet).text((4, 4), style, fill="red", font=ImageFont.load_default(size=16))
        x = 0
        for t in top: sheet.paste(t, (x, 24)); x += t.width + 2
        x = 0
        for t in bottom: sheet.paste(t, (x, 24 + 236)); x += t.width + 2
        sheet.save(f"{S}/sheets/{style}.jpg", quality=80); made.append(style)
    return made
