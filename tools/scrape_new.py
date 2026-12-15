#!/usr/bin/env python3
"""抓 Costco 台灣官網「新品推薦」(/c/whats-new) → data/new-<日期>.json＋商品圖。

用法：python3 tools/scrape_new.py

- 依官網新品清單原本的順序（官網預設排序）逐頁讀取，只用清單 API，不逐筆打商品 API。
- 多規格母商品顯示價格區間（「起」）；需登入才看得到價格的標示為 null，不猜。
- 有折扣（couponDiscount 有金額）的標成新品特價，並記下起迄日。
- 跟上一期 new-*.json 比對，第一次出現的貨號標 first_seen=本次日期（「本週新上架」）。
- 圖片只存一張 600px（images/new/<日期>/<貨號>.jpg），縮圖與放大共用，控制 repo 大小。
"""
import datetime as dt
import glob
import io
import json
import os
import sys
import time

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from categorize import classify  # noqa: E402
from scrape_costco import BASE, category_for, fetch, image_url, tw_date  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=8))
LISTING_URL = f"{BASE}/c/whats-new"
API = (f"{BASE}/rest/v2/taiwan/products/search?fields=FULL&query=%3Arelevance%3AallCategories%3Awhats-new"
       "&pageSize=100&currentPage={page}&lang=zh_TW&curr=TWD")


def main():
    now = dt.datetime.now(TZ).replace(microsecond=0)
    today = now.date().isoformat()
    prev_files = sorted(f for f in glob.glob(os.path.join(ROOT, "data", "new-*.json")) if os.path.basename(f)[4:14] < today)
    prev = json.load(open(prev_files[-1], encoding="utf-8")) if prev_files else None
    prev_date = (prev or {}).get("checked_at", "")[:10]
    # 上一期已有的貨號沿用它的 first_seen；第一次整理時沒有記錄，就用上一期的查核日
    prev_first = {i["item_no"]: i.get("first_seen") or prev_date for i in (prev or {}).get("items", [])}

    products, page, pages, total = [], 0, 1, 0
    while page < pages:
        d = json.loads(fetch(API.format(page=page))[1])
        pages, total = d["pagination"]["totalPages"], d["pagination"]["totalResults"]
        products += d.get("products", [])
        page += 1
    print(f"whats-new: {len(products)} / {total}", file=sys.stderr)

    img_dir = os.path.join(ROOT, "images", "new", today)
    os.makedirs(img_dir, exist_ok=True)
    items, seen = [], set()
    for rank, p in enumerate(products, 1):
        code = p["code"]
        if code in seen:
            continue
        seen.add(code)
        price = (p.get("price") or {}).get("value")
        base = (p.get("basePrice") or {}).get("value")
        rng = p.get("priceRange") or {}
        lo = (rng.get("minPrice") or {}).get("value")
        hi = (rng.get("maxPrice") or {}).get("value")
        cd = p.get("couponDiscount") or {}
        disc = cd.get("discountValue")
        hidden = bool(p.get("hidePriceValue"))
        decals = [x["value"].get("altText", "") for x in p.get("decalData", [])]
        url = BASE + p.get("url", "")
        src = image_url(p)
        rel = None
        if src:
            path = os.path.join(img_dir, f"{code}.jpg")
            try:
                if not os.path.exists(path):
                    im = Image.open(io.BytesIO(fetch(src)[1])).convert("RGB")
                    im.thumbnail((600, 600))
                    im.save(path, "JPEG", quality=78, optimize=True)
                    time.sleep(0.15)
                rel = os.path.relpath(path, ROOT)
            except Exception as ex:  # noqa: BLE001
                print(f"  image fail {code}: {ex}", file=sys.stderr)
        on_sale = bool(disc) and disc > 0
        items.append({
            "item_no": code,
            "rank": rank,
            "product_name": p.get("name", ""),
            "category": classify(p.get("name", ""), category_for(p.get("url", "")), code=p.get("code")),
            "is_variant_parent": bool(p.get("isBaseProduct")),
            "price_hidden": hidden,
            "base_price": None if hidden else (base if base is not None else lo),
            "discount": disc if on_sale and not hidden else None,
            "sale_price": None if hidden else (price if price is not None else lo),
            "price_max": None if hidden else hi,
            "on_sale": on_sale and not hidden,
            "starts_on": tw_date(cd.get("discountStartDate") or p.get("discountStartDate")) if on_sale else None,
            "ends_on": tw_date(cd.get("discountEndDate") or p.get("discountEndDate")) if on_sale else None,
            "stock_status": (p.get("stock") or {}).get("stockLevelStatus"),
            "badges": [x for x in decals if x and "新品推薦" not in x],
            "online_only": any("網路獨家" in x for x in decals),
            "source_url": url,
            "image_source_url": src,
            "image": rel,
            "first_seen": prev_first.get(code) or (today if prev else None),
            "checked_at": now.isoformat(),
        })
    out = {
        "source": "Costco 台灣官網新品推薦",
        "listing_url": LISTING_URL,
        "checked_at": now.isoformat(),
        "listing_item_count": total,
        "previous_file": os.path.relpath(prev_files[-1], ROOT) if prev_files else None,
        "notice": ("依官網新品推薦清單的預設順序整理；價格與庫存為查核當下快照，以官網為準。"
                   "多規格商品顯示最低價（起）；需登入才顯示價格者不列價格。"
                   + ("first_seen 為本站第一次在新品清單看到的日期。" if prev else "本期為第一次整理，下一期起標示新上架商品。")),
        "items": items,
    }
    path = os.path.join(ROOT, "data", f"new-{today}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    n_new = sum(1 for i in items if prev and i["first_seen"] == today)
    print(f"wrote {os.path.relpath(path, ROOT)}: {len(items)} items, {sum(i['on_sale'] for i in items)} on sale, "
          f"{n_new} newly listed", file=sys.stderr)


if __name__ == "__main__":
    main()
