#!/usr/bin/env python3
"""抓 UNIQLO 台灣官網「期間限定」與「特價商品」，存成 data/uniqlo-YYYY-MM-DD.json。

- 期間限定（time_doptimal）：官網有起迄時間，網站顯示優惠期間。
- 特價商品（concessional_rate）：官網永久降價，沒有固定截止日，網站標示「售完為止」。
- 分男女童嬰四個專區抓，同一商品出現在多個專區時合併，記下所有專區。
- 衣服分類（外套、上衣、褲裙…）由品名與官網分類名稱判斷。

用法：python3 tools/scrape_uniqlo.py [--max-per-section N]
"""
import argparse
import datetime as dt
import io
import json
import os
import re
import sys
import time
import urllib.request

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = dt.timezone(dt.timedelta(hours=8))
API = "https://d.uniqlo.com/tw/p/search/products/by-category"
SITE = "https://www.uniqlo.com/tw"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
GENDERS = [("women", "女裝"), ("men", "男裝"), ("kids", "童裝"), ("baby", "嬰幼兒")]
KINDS = [("limited-offers", "期間限定"), ("sale", "特價商品")]

# 衣服分類：由上往下第一個符合者
TYPES = [
    ("內衣／家居服", r"胸罩|BRA|內衣|內褲|睡衣|家居|居家|起居|浴衣|四角褲|三角褲"),
    ("配件", r"(?<!連)帽(?!T|外套|上衣)|圍巾|圍脖|披巾|手套|(?<!包)包(?!覆)|托特|皮帶|腰帶|襪|鞋|拖鞋|口罩|耳罩|傘|髮圈|髮夾"),
    ("外套／背心", r"外套|背心|羽絨|PUFFTECH|布勞森|大衣|夾克|風衣|派克|鋪棉"),
    ("洋裝／連身", r"洋裝|連身|吊帶褲"),
    ("褲裝／裙裝", r"褲|裙|LEGGINGS"),
    ("內衣／家居服", r"HEATTECH|AIRISM|發熱|保暖衣"),
    ("上衣", r"T恤|上衣|襯衫|POLO|針織|毛衣|衛衣|連帽|刷毛|開襟|高領|圓領|罩衫|女衫|長袖|短袖|TEE|UT|運動衫"),
]
TYPE_ORDER = ["外套／背心", "上衣", "褲裝／裙裝", "洋裝／連身", "內衣／家居服", "配件", "其他服飾"]


def now():
    return dt.datetime.now(TZ).replace(microsecond=0)


def post(body, tries=4):
    data = json.dumps(body).encode()
    for n in range(tries):
        try:
            req = urllib.request.Request(API, data=data, method="POST", headers={
                "User-Agent": UA, "Content-Type": "application/json", "Origin": "https://www.uniqlo.com",
                "Referer": "https://www.uniqlo.com/tw/zh_TW/"})
            with urllib.request.urlopen(req, timeout=40) as r:
                d = json.load(r)
            if not d.get("success"):
                raise RuntimeError(d.get("msg"))
            return d["resp"][0]
        except Exception as ex:  # noqa: BLE001
            if n == tries - 1:
                raise
            print(f"  retry: {ex}", file=sys.stderr)
            time.sleep(2 * (n + 1))


def section(code, limit):
    out, page = [], 1
    while True:
        r = post({"pageInfo": {"page": page, "pageSize": 100}, "belongTo": "pc", "rank": "overall",
                  "priceRange": {"low": 0, "high": 0}, "color": [], "size": [], "identity": [], "exist": [],
                  "categoryCode": code, "byCateCodeWithLineUp": False, "searchFlag": False,
                  "description": "", "stockFilter": "warehouse"})
        out += r.get("productList") or []
        if len(out) >= min(r.get("productSum") or 0, limit) or not r.get("productList"):
            return out[:limit]
        page += 1
        time.sleep(0.5)


def cloth_type(name, cats):
    up = name.upper()
    for t, rx in TYPES:
        if re.search(rx, up):
            return t
    joined = " ".join(cats or [])
    for t, rx in TYPES:
        if re.search(rx, joined.upper()):
            return t
    return "其他服飾"


def ts(ms):
    return dt.datetime.fromtimestamp(ms / 1000, TZ).date().isoformat() if ms else None


def save_thumb(url, path):
    if os.path.exists(path):
        return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=40) as r:
            im = Image.open(io.BytesIO(r.read())).convert("RGB")
        im.thumbnail((480, 480))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        im.save(path, "JPEG", quality=78, optimize=True)
        return True
    except Exception as ex:  # noqa: BLE001
        print(f"  圖片失敗 {url}: {ex}", file=sys.stderr)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-section", type=int, default=400)
    a = ap.parse_args()
    t0 = now()
    today = t0.date().isoformat()
    items, counts = {}, {}
    for kind, kind_label in KINDS:
        for g, g_label in GENDERS:
            code = f"feature-{kind}-{g}"
            prods = section(code, a.max_per_section)
            counts[code] = len(prods)
            print(f"{code}: {len(prods)}", file=sys.stderr)
            for p in prods:
                base, sale = p.get("originPrice"), p.get("minPrice")
                if base is None or sale is None or sale >= base:
                    continue
                key = p["productCode"]
                limited = kind == "limited-offers"
                begin, end = (ts(p.get("timeLimitedBegin")), ts(p.get("timeLimitedEnd"))) if limited else (None, None)
                if limited and end and end < today:
                    continue
                it = items.get(key)
                if it:
                    if g_label not in it["genders"]:
                        it["genders"].append(g_label)
                    if limited and it["offer_type"] != "期間限定":  # 期間限定優先
                        it.update(offer_type="期間限定", starts_on=begin, ends_on=end)
                    continue
                img_rel = f"images/uniqlo/{p['code']}-{p.get('defaultColor') or 'x'}.jpg"
                ok = save_thumb(SITE + p["mainPic"], os.path.join(ROOT, img_rel)) if p.get("mainPic") else False
                items[key] = {
                    "item_no": p["code"],
                    "product_code": key,
                    "product_name": (p.get("shortName") or p.get("name") or "").strip(),
                    "genders": [g_label],
                    "cloth_type": cloth_type(p.get("shortName") or p.get("name") or "", p.get("categoryName")),
                    "offer_type": kind_label,
                    "base_price": base,
                    "sale_price": sale,
                    "sale_price_max": p.get("maxPrice") if p.get("maxPrice") and p.get("maxPrice") != sale else None,
                    "discount": base - sale,
                    "starts_on": begin,
                    "ends_on": end,
                    "season": p.get("season"),
                    "rating": p.get("score"),
                    "review_count": p.get("evaluationCount"),
                    "sizes": f'{p.get("minSize") or ""}–{p.get("maxSize") or ""}'.strip("–"),
                    "colors": len(p.get("colorNums") or []),
                    "image": img_rel if ok else None,
                    "source_image_url": SITE + p["mainPic"] if p.get("mainPic") else None,
                    "source_url": f"{SITE}/zh_TW/product-detail.html?productCode={key}",
                    "section": code,
                }
            time.sleep(0.5)
    out = {
        "source": "UNIQLO 台灣官網 期間限定／特價商品",
        "listing_urls": [f"{SITE}/zh_TW/c/feature-{k}-{g}.html" for k, _ in KINDS for g, _ in GENDERS],
        "checked_at": t0.isoformat(),
        "section_counts": counts,
        "note": "期間限定有官網起迄日；特價商品為官網降價，無固定截止日（售完為止）。價格以官網為準，實體店可能不同。",
        "items": sorted(items.values(), key=lambda i: (i["offer_type"] != "期間限定", TYPE_ORDER.index(i["cloth_type"]), -i["discount"])),
    }
    path = os.path.join(ROOT, "data", f"uniqlo-{today}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    n_lim = sum(1 for i in out["items"] if i["offer_type"] == "期間限定")
    print(f"wrote {path}: {len(out['items'])} 項（期間限定 {n_lim}）", file=sys.stderr)


if __name__ == "__main__":
    main()
