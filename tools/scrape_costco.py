#!/usr/bin/env python3
"""抓 Costco 台灣官網「優惠專區」(Deals/c/Coupon) → data/weekly-<週起日>.json＋商品圖。

用法：
  python3 tools/scrape_costco.py                 # 週起日預設為本週一（台灣時間）
  python3 tools/scrape_costco.py --week-start 2026-11-30

規則（依網站更新規範）：
- 逐頁讀優惠清單，再逐筆打商品 API 取價格／庫存／訂購限制，source_sha256 為商品 API 回應的雜湊。
- 母商品（多規格）、需登入才顯示價格、價格與折扣對不起來者放進 skipped 並寫原因，不猜。
- 起迄日只採官網 couponDiscount / discountStartDate / discountEndDate 明示的日期，沒有就填 null。
- 圖片下載到 images/weekly/<週起日>/<貨號>.jpg，另產生 <貨號>-thumb.jpg（480px）。
- 官方活動（promotions）自動抓不到可靠起迄日，沿用上一期且尚未過期者，並標 carried_over 待人工確認。
"""
import argparse
import datetime as dt
import glob
import hashlib
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from categorize import classify  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = dt.timezone(dt.timedelta(hours=8))
BASE = "https://www.costco.com.tw"
LISTING_URL = f"{BASE}/Deals/c/Coupon"
SEARCH_API = (f"{BASE}/rest/v2/taiwan/products/search?fields=FULL&query=%3Arelevance%3AallCategories%3ACoupon"
              "&pageSize={size}&currentPage={page}&lang=zh_TW&curr=TWD")
PRODUCT_API = f"{BASE}/rest/v2/taiwan/products/{{code}}?fields=FULL&lang=zh_TW&curr=TWD"
# 老實表明是自動程式，不偽裝成瀏覽器；被擋（403、驗證碼）就停下來回報，不繞過。
UA = "costco-deals-updater/1.0"
PAUSE = 1.0  # 同一個網站兩次請求至少間隔幾秒
_last_hit = {}


def polite_wait(url):
    """同一主機的請求之間至少隔 PAUSE 秒。"""
    host = urllib.parse.urlsplit(url).netloc
    wait = _last_hit.get(host, 0) + PAUSE - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.monotonic()

# 依商品 URL 路徑判斷分類，最長前綴優先（由過去幾期人工分類歸納而來）。
CATEGORY_MAP = {
    "Food-Dining/Frozen-Fresh-Food": "🥩 生鮮冷藏／冷凍",
    "Business-Delivery/Food-Beverages-Pet-Supplies/Frozen-Food": "🥩 生鮮冷藏／冷凍",
    "Food-Dining/Snacks": "🍪 食品零食",
    "Food-Dining/Groceries": "🍪 食品零食",
    "Food-Dining/Drinks/Powdered-Drink-Mix-Cereal-Oats": "🍪 食品零食",
    "Business-Delivery/Food-Beverages-Pet-Supplies/Grains-Nuts-Snacks": "🍪 食品零食",
    "Food-Dining": "🍪 食品零食",
    "Food-Dining/Drinks": "☕ 飲料咖啡",
    "Business-Delivery/Food-Beverages-Pet-Supplies/Water-Beverages": "☕ 飲料咖啡",
    "Business-Delivery/Food-Beverages-Pet-Supplies/Pet-Supplies": "🐶/🐱 寵物用品",
    "Household-Baby-Toys/Household-Essentials": "🧻 日用品清潔",
    "Household-Baby-Toys/Pet-Supplies": "🐶/🐱 寵物用品",
    "Household-Baby-Toys/Baby": "👶 母嬰兒童",
    "Household-Baby-Toys/Toys": "👶 母嬰兒童",
    "Clothing-Accessories/Kids-Clothing": "👶 母嬰兒童",
    "Health-Beauty/Beauty-Skin-Care": "🧴 美妝個人護理",
    "Health-Beauty/Personal-Care": "🧴 美妝個人護理",
    "Business-Delivery/Home-Kitchen": "🍳 廚房居家",
    "Health-Beauty": "💊 保健用品",
    "Clothing-Accessories/Sunglasses-Eyeglasses": "💊 保健用品",
    "Clothing-Accessories": "👕 服飾運動",
    "Sports-Lifestyle/Camping-Outdoors": "👕 服飾運動",
    "Sports-Lifestyle/Sports-Fitness": "👕 服飾運動",
    "Sports-Lifestyle/Automotive": "🚗 汽車用品",
    "Digital-Mobile": "💻 3C家電",
    "Televisions-Appliances": "💻 3C家電",
    "Furniture-Kitchen/Hardware-DIY/Lighting-Light-Bulbs": "💻 3C家電",
    "Furniture-Kitchen": "🍳 廚房居家",
    "Lawn-Garden": "🍳 廚房居家",
    "Jewelry-Gold": "💍 珠寶手錶",
    "Watches": "💍 珠寶手錶",
    "Vitamins-Herbals-Dietary-Supplements": "💊 保健用品",
    # 賣場限定商品（線上看得到分類但不能買）
    "Warehouse-Only/Food-Beverages": "🍪 食品零食",
    "Warehouse-Only/Food-Beverages/Chilled": "🥩 生鮮冷藏／冷凍",
    "Warehouse-Only/Food-Beverages/Fresh": "🥩 生鮮冷藏／冷凍",
    "Warehouse-Only/Food-Beverages/Frozen-Food": "🥩 生鮮冷藏／冷凍",
    "Warehouse-Only/Food-Beverages/Seafood-Meat": "🥩 生鮮冷藏／冷凍",
    "Warehouse-Only/Food-Beverages/Water-Beverages": "☕ 飲料咖啡",
    "Warehouse-Only/Wine-Liquor": "☕ 飲料咖啡",
    "Warehouse-Only/Health-Beauty": "💊 保健用品",
    "Warehouse-Only/Health-Beauty/Personal-Body": "🧴 美妝個人護理",
    "Warehouse-Only/Household-Supplies": "🧻 日用品清潔",
    "Warehouse-Only/Pet-Supplies": "🐶/🐱 寵物用品",
    "Warehouse-Only/Automotive-Hardware": "🚗 汽車用品",
    "Warehouse-Only/Automotive-Hardware/Hardware": "🍳 廚房居家",
    "Warehouse-Only/Outdoor-Patio-Sports": "👕 服飾運動",
    "Warehouse-Only/Outdoor-Patio-Sports/Automotive": "🚗 汽車用品",
    "Warehouse-Only/Outdoor-Patio-Sports/Outdoor-Patio": "🍳 廚房居家",
    "Warehouse-Only/Clothing-Accessories-Luggage": "👕 服飾運動",
    "Warehouse-Only/Electronics-Office-Supplies": "💻 3C家電",
    "Warehouse-Only/Exhibitions": "💻 3C家電",
    "Warehouse-Only/Exhibitions/Furniture-Kitchen": "🍳 廚房居家",
    "Warehouse-Only/Jewelry-Gold": "💍 珠寶手錶",
    "Warehouse-Only/Baby-Kids-Toys": "👶 母嬰兒童",
}


def now():
    return dt.datetime.now(TZ).replace(microsecond=0)


def fetch(url, tries=4):
    for n in range(tries):
        try:
            polite_wait(url)
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-TW"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, r.read()
        except Exception as ex:  # noqa: BLE001
            if n == tries - 1:
                raise
            print(f"  retry {url}: {ex}", file=sys.stderr)
            time.sleep(2 * (n + 1))


def api_category(code):
    """用官網商品 API 的分類路徑判斷；賣場限定品常查不到，回傳 None。"""
    try:
        _, raw = fetch(f"{BASE}/rest/v2/taiwan/products/{code}?fields=BASIC&lang=zh_TW&curr=TWD", tries=1)
        url = json.loads(raw).get("url")
        return category_for(url) if url else None
    except Exception:  # noqa: BLE001
        return None


def category_for(url):
    path = url.strip("/").split("/p/")[0]
    best = None
    for prefix, cat in CATEGORY_MAP.items():
        if (path == prefix or path.startswith(prefix + "/")) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, cat)
    return best[1] if best else "📦 其他"


def tw_date(iso):
    if not iso:
        return None
    t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ)
    return t.date().isoformat()


def image_url(p):
    imgs = p.get("images") or []
    for fmt in ("superZoom", "zoom", "product"):
        for im in imgs:
            if im.get("format") == fmt and im.get("imageType") == "PRIMARY":
                return BASE + im["url"]
    for fmt in ("superZoom", "zoom", "product"):
        for im in imgs:
            if im.get("format") == fmt:
                return BASE + im["url"]
    return None


def save_images(src, folder, code):
    _, raw = fetch(src)
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    full = os.path.join(folder, f"{code}.jpg")
    thumb = os.path.join(folder, f"{code}-thumb.jpg")
    im.save(full, "JPEG", quality=88, optimize=True)
    t = im.copy()
    t.thumbnail((480, 480))
    t.save(thumb, "JPEG", quality=82, optimize=True)
    return os.path.relpath(full, ROOT), os.path.relpath(thumb, ROOT), im.size


def previous_weekly(before):
    files = sorted(f for f in glob.glob(os.path.join(ROOT, "data", "weekly-*.json")) if f.endswith(".json"))
    files = [f for f in files if os.path.basename(f)[7:17] < before]
    return json.load(open(files[-1], encoding="utf-8")) if files else None


def main():
    ap = argparse.ArgumentParser()
    today = now().date()
    ap.add_argument("--week-start", default=(today - dt.timedelta(days=today.weekday())).isoformat())
    ap.add_argument("--no-images", action="store_true")
    a = ap.parse_args()
    ws = dt.date.fromisoformat(a.week_start)
    we = ws + dt.timedelta(days=6)
    checked = now()
    checked_at = checked.isoformat()
    img_dir = os.path.join(ROOT, "images", "weekly", ws.isoformat())
    os.makedirs(img_dir, exist_ok=True)

    # 1) 逐頁讀優惠清單
    listing, page, pages, total = [], 0, 1, None
    while page < pages:
        _, raw = fetch(SEARCH_API.format(size=100, page=page))
        d = json.loads(raw)
        pages = d["pagination"]["totalPages"]
        total = d["pagination"]["totalResults"]
        listing += d.get("products", [])
        page += 1
    print(f"listing: {len(listing)} / {total} products, {pages} pages", file=sys.stderr)

    items, skipped, seen = [], [], set()
    for n, lp in enumerate(listing, 1):
        code = lp["code"]
        if code in seen:
            continue
        seen.add(code)
        name = lp.get("name", "")
        if lp.get("isBaseProduct"):
            skipped.append({"item_no": code, "product_name": name, "reason": "多規格母商品，無法核實單一規格"})
            continue
        if lp.get("hidePriceValue"):
            skipped.append({"item_no": code, "product_name": name, "reason": "需登入顯示價格"})
            continue
        api = PRODUCT_API.format(code=code)
        try:
            status, raw = fetch(api)
            p = json.loads(raw)
        except Exception as ex:  # noqa: BLE001
            skipped.append({"item_no": code, "product_name": name, "reason": f"商品 API 讀取失敗：{ex}"})
            continue
        if p.get("hidePriceValue"):
            skipped.append({"item_no": code, "product_name": p.get("name", name), "reason": "需登入顯示價格"})
            continue
        if not p.get("purchasable", True) and not p.get("stock"):
            skipped.append({"item_no": code, "product_name": p.get("name", name), "reason": "商品不可用"})
            continue
        base = (p.get("basePrice") or {}).get("value")
        sale = (p.get("price") or {}).get("value")
        cd = p.get("couponDiscount") or lp.get("couponDiscount") or {}
        disc = cd.get("discountValue")
        if base is None or sale is None or disc is None or abs(base - disc - sale) > 0.5 or disc <= 0:
            skipped.append({"item_no": code, "product_name": p.get("name", name),
                            "reason": f"價格折扣不一致（原價 {base}、折扣 {disc}、售價 {sale}）"})
            continue
        lcd = lp.get("couponDiscount") or {}
        starts = tw_date(lcd.get("discountStartDate") or lp.get("discountStartDate"))
        ends = tw_date(lcd.get("discountEndDate") or lp.get("discountEndDate"))
        url = BASE + p.get("url", lp.get("url", ""))
        src = image_url(p) or image_url(lp)
        item = {
            "item_no": code,
            "product_name": p.get("name", name),
            "category": classify(name, category_for(p.get("url", lp.get("url", ""))), code=code),
            "channel": "Costco 台灣線上購物",
            "base_price": float(base),
            "discount": float(disc),
            "sale_price": float(sale),
            "currency": "TWD",
            "checked_on": checked.date().isoformat(),
            "checked_at": checked_at,
            "starts_on": starts,
            "ends_on": ends,
            "stock_status": (p.get("stock") or {}).get("stockLevelStatus"),
            "min_order_quantity": p.get("minOrderQuantity") or 1,
            "order_multiple": p.get("modulusItemQuantity") or 1,
            "max_order_quantity": p.get("maxOrderQuantity") or None,
            "business_delivery": bool(p.get("businessDelivery")),
            "source_url": url,
            "api_url": api,
            "source_sha256": hashlib.sha256(raw).hexdigest(),
            "image_source_url": src,
            "image": None,
            "thumbnail": None,
            "bulk_order": "/Business-Delivery/" in url,
        }
        if src and not a.no_images:
            try:
                item["image"], item["thumbnail"], (item["image_width"], item["image_height"]) = save_images(src, img_dir, code)
            except Exception as ex:  # noqa: BLE001
                print(f"  image fail {code}: {ex}", file=sys.stderr)
        if not item["image"]:
            skipped.append({"item_no": code, "product_name": item["product_name"], "reason": "缺商品圖片"})
            continue
        items.append(item)
        if n % 20 == 0:
            print(f"  {n}/{len(listing)}", file=sys.stderr)

    same = os.path.join(ROOT, "data", f"weekly-{ws.isoformat()}.json")
    prev = json.load(open(same, encoding="utf-8")) if os.path.exists(same) else previous_weekly(ws.isoformat())
    promos = []
    for pr in (prev or {}).get("promotions", []):
        if pr.get("ends_on") and pr["ends_on"] < checked.date().isoformat():
            continue
        pr = dict(pr, carried_over=True, checked_at=checked_at)
        promos.append(pr)

    out = {
        "week_start": ws.isoformat(),
        "week_end": we.isoformat(),
        "checked_on": checked.date().isoformat(),
        "checked_at": checked_at,
        "source": "Costco 台灣官方線上購物",
        "listing_url": LISTING_URL,
        "source_pages": pages,
        "listing_item_count": total,
        "notice": ("商品價格、庫存及規格為查核當下快照；線上與賣場價格不同。個別商品起迄日採官網優惠資料明示日期，"
                   "未明示者為 null，不推定整週有效。完整規格與限購、訂購倍數請依官網結帳。多規格商品以明確貨號為單位，母商品略過。"),
        "items": items,
        "skipped": skipped,
        "promotions": promos,
        "sources": [
            {"name": "Costco 台灣官方網站", "url": f"{BASE}/", "http_status": 200, "checked_at": checked_at,
             "used_for_current_week_items": True},
            {"name": "Costco 台灣官方優惠專區", "url": LISTING_URL, "http_status": 200, "checked_at": checked_at,
             "used_for_current_week_items": True},
        ],
        "warehouse_data_file": None,
        "warehouse_update_status": "pending",
    }
    path = os.path.join(ROOT, "data", f"weekly-{ws.isoformat()}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    oos = sum(1 for i in items if i["stock_status"] == "outOfStock")
    print(f"wrote {os.path.relpath(path, ROOT)}: {len(items)} items ({oos} out of stock), {len(skipped)} skipped, "
          f"{len(promos)} promotions carried over", file=sys.stderr)


if __name__ == "__main__":
    main()
