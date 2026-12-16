#!/usr/bin/env python3
"""抓今購百科「賣場新商品」→ data/storenew-<日期>.json＋商品照片。

今購每在賣場看到一項商品就發一篇單品文章（標題含 #貨號，ACF 欄位有價格），
「賣場目擊新商品週報」也是從這些文章整理出來的。這支程式用 WordPress 公開 API
抓最近 N 天新建立的單品文章，排除懶人包、目擊情報、討論、抽獎等文章類型。

用法：python3 tools/scrape_daybuy_new.py [--days 21]

- 同一貨號多篇時只留最新一篇；標題沒有 #貨號 的（例如美食區餐點）也收，貨號留空。
- 價格取文章的價格欄位（今購整理的賣場標價，非官方）；沒有就填 null。
- 照片只存一張 600px（images/daybuy-new/<日期>/<文章ID>.jpg）。
"""
import argparse
import datetime as dt
import html
import io
import json
import os
import re
import sys
import time
import urllib.parse

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from scrape_costco import api_category, fetch  # noqa: E402
from categorize import classify  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=8))
WP = "https://www.daybuy.tw/wp-json/wp/v2"
COSTCO_CAT = 280
# 不是單品的文章類型：懶人包、賣場目擊情報（含新商品週報）、話題討論、抽獎、開箱、未分類
EXCLUDE_TOP = {282, 283, 530, 12081, 12061, 12065, 281, 12068, 1}
# 今購分類（最上層或特定子分類）→ 網站分類
CAT_MAP = {
    303: "🥩 生鮮冷藏／冷凍", 297: "☕ 飲料咖啡", 285: "☕ 飲料咖啡", 284: "🍪 食品零食",
    291: "💻 3C家電", 287: "🧴 美妝個人護理", 286: "💊 保健用品", 288: "🍳 廚房居家",
    295: "🐶/🐱 寵物用品", 292: "👕 服飾運動", 290: "👕 服飾運動", 293: "🚗 汽車用品",
    289: "👶 母嬰兒童", 294: "📦 其他",
}


def get_json(url):
    return json.loads(fetch(url)[1])


def all_categories():
    cats, page = {}, 1
    while True:
        d = get_json(f"{WP}/categories?per_page=100&page={page}&_fields=id,name,parent")
        for c in d:
            cats[c["id"]] = c
        if len(d) < 100:
            return cats
        page += 1


def chain(cid, cats):
    out = []
    while cid in cats and cid not in out:
        out.append(cid)
        cid = cats[cid]["parent"]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    a = ap.parse_args()
    now = dt.datetime.now(TZ).replace(microsecond=0)
    today = now.date().isoformat()
    since = (now - dt.timedelta(days=a.days)).strftime("%Y-%m-%dT00:00:00")
    cats = all_categories()

    posts, page = [], 1
    while True:
        d = get_json(f"{WP}/posts?categories={COSTCO_CAT}&after={since}&per_page=100&page={page}"
                     "&_fields=id,date,title,link,categories,acf,featured_media,excerpt")
        posts += d
        if len(d) < 100:
            break
        page += 1

    img_dir = os.path.join(ROOT, "images", "daybuy-new", today)
    os.makedirs(img_dir, exist_ok=True)
    items, seen, skipped = [], set(), 0
    for p in sorted(posts, key=lambda x: x["date"], reverse=True):
        tops = set()
        for c in p["categories"]:
            tops |= set(chain(c, cats))
        if tops & EXCLUDE_TOP:
            skipped += 1
            continue
        title = html.unescape(p["title"]["rendered"]).strip()
        m = re.search(r"#\s?(\d{4,8})\s*$", title)
        code = m.group(1) if m else None
        name = re.sub(r"\s*#\s?\d{4,8}\s*$", "", title).strip()
        key = code or title
        if key in seen:
            continue
        seen.add(key)
        acf = p.get("acf") or {}
        price = None
        mp = re.search(r"\d[\d,]*", str(acf.get("price") or ""))
        if mp:
            price = float(mp.group(0).replace(",", ""))
        unit = "每公斤" if re.search(r"KG|公斤", str(acf.get("price") or ""), re.I) else None
        category = "📦 其他"
        for c in p["categories"]:
            for cid in chain(c, cats):
                if cid in CAT_MAP:
                    category = CAT_MAP[cid]
                    break
            if category != "📦 其他":
                break
        # 精確子分類優先（冷凍、飲品）
        allc = {x for c in p["categories"] for x in chain(c, cats)}
        for sub in (303, 297):
            if sub in allc:
                category = CAT_MAP[sub]
        # 官網分類路徑最準；查不到再用名稱強規則，最後才用今購分類
        category = classify(title, api_category(code) if code else None, hint=category, code=code)
        img_rel, src = None, None
        if p.get("featured_media"):
            try:
                mdat = get_json(f"{WP}/media/{p['featured_media']}?_fields=source_url")
                src = mdat.get("source_url")
                path = os.path.join(img_dir, f"{p['id']}.jpg")
                if src and not os.path.exists(path):
                    im = Image.open(io.BytesIO(fetch(urllib.parse.quote(src, safe=":/%?=&"))[1])).convert("RGB")
                    im.thumbnail((600, 600))
                    im.save(path, "JPEG", quality=78, optimize=True)
                    time.sleep(0.1)
                img_rel = os.path.relpath(path, ROOT) if src else None
            except Exception as ex:  # noqa: BLE001
                print(f"  image fail {p['id']}: {ex}", file=sys.stderr)
        desc = html.unescape(re.sub(r"<[^>]+>", "", (p.get("excerpt") or {}).get("rendered", ""))).strip()
        desc = re.sub(r"\s*(…|\[&hellip;\]|\.\.\.)\s*$", "", desc)
        items.append({
            "item_no": code,
            "product_name": name,
            "category": category,
            "channel": "賣場新商品（今購非官方整理）",
            "sighted_on": p["date"][:10],
            "sale_price": price,
            "price_unit": unit,
            "specification": acf.get("specification") or None,
            "quantity": acf.get("quantity") or None,
            "description": desc[:160] or None,
            "image": img_rel,
            "source_image_url": src,
            "source_url": p["link"],
            "post_id": p["id"],
        })
    out = {
        "source": "今購百科 Daybuy 單品文章（賣場新商品）",
        "source_api": f"{WP}/posts?categories={COSTCO_CAT}&after={since}",
        "checked_at": now.isoformat(),
        "window_days": a.days,
        "since": since[:10],
        "notice": ("今購在賣場看到商品時發的單品文章，依發文日期排列；價格為今購整理的賣場標價，非官方，"
                   "以現場與價牌為準。已排除懶人包、目擊情報、討論與抽獎文章。同一貨號只留最新一篇。"),
        "skipped_non_product_posts": skipped,
        "items": items,
    }
    path = os.path.join(ROOT, "data", f"storenew-{today}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"wrote {os.path.relpath(path, ROOT)}: {len(items)} items since {since[:10]} "
          f"({sum(i['sale_price'] is not None for i in items)} with price)", file=sys.stderr)


if __name__ == "__main__":
    main()
