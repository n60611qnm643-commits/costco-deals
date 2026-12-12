#!/usr/bin/env python3
"""抓今購百科最新「好市多賣場優惠目擊」文章 → data/daybuy-<目擊日>.json＋價牌照片。

用法：
  python3 tools/scrape_daybuy.py                         # 自動找 /costco/ 最新目擊文章
  python3 tools/scrape_daybuy.py --url https://www.daybuy.tw/costco/285266/
  python3 tools/scrape_daybuy.py --work /path/to/scratch   # PDF 與暫存檔放這裡（不進 repo）

規則（依網站更新規範）：
- 用 Chromium 開文章，另存整篇 PDF（記錄檔名、SHA256、大小、頁數；PDF 不進 repo）。
- 只收正文「-優惠目擊情報-」之後、有貨號圖說的商品照片；封面、導覽、廣告、
  無圖說照片（「尚未整理完畢」）、推薦文章全部寫進 excluded。
- 圖說的原價／折價／特價是今購轉錄自價牌，存在 caption_* 欄位並標 price_source；
  網頁一律註明「以價牌照片為準」。看不到的欄位填 null，不用線上價代填。
- 截止日只填價牌看得到的：此程式不讀價牌文字，ends_on 一律 null，由人工核對後補。
- 文章宣稱的商品數 vs 實際收錄數，不一致寫進 notice。
"""
import argparse
import datetime as dt
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from scrape_costco import CATEGORY_MAP, category_for, fetch  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=8))
LIST_URL = "https://www.daybuy.tw/costco/"
CAPTION = re.compile(
    r"^(?P<name>.*?)\s*(?P<codes>(?:#\s?\d{4,8}[\s/、]*)+)\s*"
    r"(?:原價[:：]\s*(?P<base>[\d,]+)\s*元?)?\s*(?:折價[:：]\s*(?P<disc>[\d,]+)\s*元?)?\s*"
    r"(?:特價[:：]\s*(?P<sale>[\d,]+)\s*元?)?", re.S)

KEYWORDS = [
    ("🥩 生鮮冷藏／冷凍", "雪糕 雪酥 冰淇淋 冷凍 冷藏 牛 豬 雞 魚 蝦 海鮮 肉 下巴 鮭 干貝 蟹"),
    ("🐶/🐱 寵物用品", "貓 狗 犬 寵物 PET"),
    ("☕ 飲料咖啡", "咖啡豆 即溶 茶包 飲料 果汁 牛奶 氣泡水 礦泉水 拿鐵 奶茶 分解茶 深焙咖啡 運動飲料 豆漿 優酪乳 發酵乳 酒 啤酒 威士忌 高梁 葡萄酒"),
    ("💻 3C家電", "機 燈 揚聲器 喇叭 耳機 螢幕 顯示器 電視 冰箱 冷凍櫃 吹風 鍵盤 攝影機 充電 延長線 旅充 電源 手電筒 牙刷 清淨 除濕 吸塵 掃地 洗地 投影 PS5 SWITCH IPAD 滑鼠 體重計"),
    ("🍳 廚房居家", "砧板 推車 瓦斯 鍋 餐具 瀝水 椅 沙發 床 枕 被 毯 收納 刀 杯 壺 墊 櫃 桌 馬桶"),
    ("🧴 美妝個人護理", "衛生棉 乳 霜 面膜 洗髮 沐浴 化妝 刮鬍 髮 牙膏 精華 防曬"),
    ("💊 保健用品", "魚油 益生菌 維他命 錠 膠囊 葉黃素 保健"),
    ("🧻 日用品清潔", "衛生紙 洗衣 清潔 廚房紙巾 洗碗 濕巾"),
    ("👶 母嬰兒童", "LEGO 樂高 玩具 嬰兒 兒童 尿布 紙尿褲"),
    ("👕 服飾運動", "褲 衣 外套 鞋 襪 背心 帽 包 行李箱 運動"),
    ("🚗 汽車用品", "汽車 輪胎 機油 救車 頭盔 雨刷"),
    ("🍪 食品零食", "餅 糖 巧克力 洋芋片 堅果 麵 米 零嘴 果乾 醬"),
]


def now():
    return dt.datetime.now(TZ).replace(microsecond=0)


def num(s):
    return float(s.replace(",", "")) if s else None


def latest_article():
    _, raw = fetch(LIST_URL)
    h = raw.decode("utf-8", "replace")
    best = None
    for m in re.finditer(r'href="(https://www\.daybuy\.tw/costco/(\d+)/)"[^>]*>(.*?)</a>', h, re.S):
        title = re.sub(r"<[^>]+>", "", m.group(3)).strip()
        if re.search(r"目擊情報|現場優惠情報", title) and "預告" not in title:
            pid = int(m.group(2))
            if best is None or pid > best[0]:
                best = (pid, m.group(1), title)
    if not best:
        sys.exit("找不到今購目擊文章")
    return best[1], best[2]


def observed_date(title, fallback):
    m = re.search(r"(20\d\d)/(\d{1,2})/(\d{1,2})", title)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    m = re.search(r"(\d{1,2})/(\d{1,2})", title)
    if m:
        return dt.date(fallback.year, int(m.group(1)), int(m.group(2))).isoformat()
    return fallback.isoformat()


def guess_category(code, name, cache):
    if code in cache:
        return cache[code]
    cat = None
    try:
        _, raw = fetch(f"https://www.costco.com.tw/rest/v2/taiwan/products/{code}?fields=BASIC&lang=zh_TW&curr=TWD", tries=1)
        url = json.loads(raw).get("url")
        if url:
            c = category_for(url)
            cat = c if c != "📦 其他" else None
    except Exception:  # noqa: BLE001 — 賣場商品常不在線上，查不到就用關鍵字
        pass
    if not cat:
        up = name.upper()
        for c, kws in KEYWORDS:
            if any(k in up for k in kws.split()):
                cat = c
                break
    cache[code] = cat or "📦 其他"
    time.sleep(0.2)
    return cache[code]


def save_photo(url, full_path, thumb_path, full_size=1600, quality=85):
    _, raw = fetch(urllib.parse.quote(url, safe=":/%?=&"))
    im = Image.open(io.BytesIO(raw))
    im = im.convert("RGB")
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
    full = im.copy()
    full.thumbnail((full_size, full_size))
    full.save(full_path, "JPEG", quality=quality, optimize=True)
    t = im.copy()
    t.thumbnail((480, 480))
    t.save(thumb_path, "JPEG", quality=82, optimize=True)
    return full.size, os.path.getsize(full_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--work", default=tempfile.mkdtemp(prefix="daybuy-"))
    ap.add_argument("--full-size", type=int, default=1600, help="原圖最長邊；黑五等大量天數可用 1100 減少 repo 大小")
    a = ap.parse_args()
    if a.url:
        url, title = a.url, None
    else:
        url, title = latest_article()
    aid = re.search(r"/(\d+)/?$", url).group(1)
    for f in os.listdir(os.path.join(ROOT, "data")):
        if f.startswith("daybuy-") and f.endswith(".json"):
            try:
                if json.load(open(os.path.join(ROOT, "data", f), encoding="utf-8")).get("source_url") == url:
                    print(f"{url} 已處理過（data/{f}），不覆蓋人工核對結果", file=sys.stderr)
                    return
            except Exception:  # noqa: BLE001
                pass
    os.makedirs(a.work, exist_ok=True)
    nodes_path = os.path.join(a.work, f"daybuy-{aid}.json")
    pdf_path = os.path.join(a.work, f"daybuy-{aid}.pdf")
    subprocess.run(["node", os.path.join(ROOT, "tools", "daybuy_render.js"), url, nodes_path, pdf_path], check=True)
    page = json.load(open(nodes_path, encoding="utf-8"))
    title = title or page["title"].split(" - ")[0]
    processed = now()
    obs = observed_date(title, processed.date())
    nodes = page["nodes"]

    # 文章宣稱數：在「已公佈懶人包」清單中找本篇日期那行的「共收錄N項」
    claimed = None
    md = f"{int(obs[5:7])}/{int(obs[8:10])}"
    for n in nodes:
        t = n.get("text", "")
        m = re.search(r"共收錄\s*(\d+)\s*項", t)
        if m and md in t:
            claimed = int(m.group(1))

    start = next((i for i, n in enumerate(nodes) if "優惠目擊情報-" in n.get("text", "")), None)
    if start is None:  # 一般週間目擊：開頭寫「共有 N 項特價商品」，之後是「照片＋品名 #貨號」
        start = next((i for i, n in enumerate(nodes) if re.search(r"共有\s*\d+\s*項", n.get("text", ""))), None)
    if start is None:
        start = next((i for i, n in enumerate(nodes) if re.search(r"原價[:：]", n.get("text", ""))), 0) - 1
    if start < 0:  # 週末「現場優惠情報」：無共有N項，開頭說明後直接是「照片＋品名 #貨號」
        cap = next(i for i, n in enumerate(nodes)
                   if i > 0 and "img" in nodes[i - 1] and re.search(r"#\s?\d{4,8}\s*$", n.get("text", "")))
        start = cap - 1
        while start > 0 and "img" in nodes[start - 1]:
            start -= 1
        start -= 1
    if claimed is None:
        for n in nodes:
            m = re.search(r"共有\s*(\d+)\s*項", n.get("text", ""))
            if m:
                claimed = int(m.group(1))
                break
    excluded = [{"node_range": [0, start], "reason": "文章開頭：活動說明、懶人包導覽與封面圖，非商品價牌。"}]

    # 依序分組：連續圖片 → 其後連續圖說
    groups, imgs, caps = [], [], []
    tail_note_idx = None
    for i in range(start + 1, len(nodes)):
        n = nodes[i]
        if "img" in n:
            if caps:
                groups.append((imgs, caps))
                imgs, caps = [], []
            imgs.append((i, n))
        else:
            t = n["text"]
            # 文末社群連結，或側邊欄重複出現的文章摘要／最近更新清單：到這裡就停
            if re.search(r"尚未整理|Telegram|t\.me/|加入|複製文章連結|共有\s*\d+\s*項|\|\s*20\d\d-\d\d-\d\d", t):
                tail_note_idx = i
                break
            if re.search(r"#\s?\d{4,8}", t):
                caps.append((i, t))
    if caps:
        groups.append((imgs, caps))
        imgs = []
    leftover = imgs  # 結尾沒有圖說的照片
    trailer_start = tail_note_idx if tail_note_idx is not None else len(nodes)
    if leftover:
        excluded.append({"node_range": [leftover[0][0], leftover[-1][0]],
                         "images": [n["img"] for _, n in leftover],
                         "reason": f"{len(leftover)} 張照片無圖說（原文標示尚未整理完畢），無法由照片外資訊核實貨號，未收錄。"})
    excluded.append({"node_range": [trailer_start, len(nodes) - 1], "reason": "文末社群連結、廣告與推薦內容。"})

    full_dir = os.path.join(ROOT, "images", "full", obs)
    thumb_dir = os.path.join(ROOT, "images", "thumb", obs)
    items, cache, seen, issues = [], {}, set(), []
    for gi, (gimgs, gcaps) in enumerate(groups, 1):
        if not gimgs:
            issues.append(f"第 {gi} 組圖說沒有對應照片：{gcaps[0][1][:30]}")
            continue
        # 圖片數＝圖說數：依序配對；否則所有圖說共用整組圖片
        # 經人工核對（2026-12-01）：價牌幾乎都在「圖說前最後一張照片」，前面的照片常是
        # 陳列照或其他沒有圖說的商品，所以多對一時只取最後一張，其餘列入待核對。
        if len(gimgs) == len(gcaps):
            pairs = [([im], cap) for im, cap in zip(gimgs, gcaps)]
        else:
            pairs = [([gimgs[-1]], cap) for cap in gcaps]
            issues.append(f"第 {gi} 組 {len(gimgs)} 張照片對 {len(gcaps)} 則圖說，主圖取最後一張；"
                          f"其餘 {len(gimgs) - 1} 張未收錄，可能含沒有圖說的商品，需人工核對。")
        for pimgs, (ci, text) in pairs:
            m = CAPTION.match(text.replace("\n", " "))
            if not m:
                issues.append(f"圖說無法解析：{text[:40]}")
                continue
            codes = re.findall(r"\d{4,8}", m.group("codes"))
            code = codes[0]
            if code in seen:
                issues.append(f"#{code} 重複出現，只收第一次。")
                continue
            seen.add(code)
            name = re.sub(r"\s+", " ", m.group("name")).strip()
            img_paths = []
            w = h = size = None
            for k, (_, im) in enumerate(pimgs):
                suffix = "" if k == 0 else f"-{k + 1}"
                fp = os.path.join(full_dir, f"{code}{suffix}.jpg")
                tp = os.path.join(thumb_dir, f"{code}{suffix}.jpg")
                try:
                    (iw, ih), isz = save_photo(im["img"], fp, tp, a.full_size, 85 if a.full_size >= 1600 else 78)
                except Exception as ex:  # noqa: BLE001
                    issues.append(f"#{code} 圖片下載失敗：{ex}")
                    continue
                if k == 0:
                    w, h, size = iw, ih, isz
                img_paths.append({"image": os.path.relpath(fp, ROOT), "thumbnail": os.path.relpath(tp, ROOT),
                                  "source_image_url": im["img"]})
            if not img_paths:
                continue
            base, disc, sale = num(m.group("base")), num(m.group("disc")), num(m.group("sale"))
            consistent = None not in (base, disc, sale) and abs(base - disc - sale) < 0.5
            if None not in (base, disc, sale) and not consistent:
                issues.append(f"#{code} 圖說價格不一致（{base}-{disc}≠{sale}），價格欄留空。")
            item = {
                "item_no": code,
                "item_nos": codes,
                "product_name": name,
                "category": guess_category(code, name, cache),
                "channel": "賣場目擊（非官方整理）",
                "observed_on": obs,
                "source_node_index": ci,
                "source_caption": text,
                "image": img_paths[0]["image"],
                "thumbnail": img_paths[0]["thumbnail"],
                "source_image_url": img_paths[0]["source_image_url"],
                "extra_images": img_paths[1:],
                "width": w,
                "height": h,
                "size_bytes": size,
                "caption_base_price": base if consistent else None,
                "caption_discount": disc if consistent else None,
                "caption_sale_price": sale if consistent else None,
                "sale_price": sale if consistent else None,
                "discount": disc if consistent else None,
                "price_source": "今購圖說（轉錄自價牌，以價牌照片為準）" if consistent else None,
                "ends_on": None,
                "date_note": "未能可靠核實截止日期，不推定優惠有效期間。",
                "price_note": ("價格取自今購圖說，請點圖以價牌照片為準；不以線上價格代填。" if consistent else
                               "現場價格、折扣與限購條件請點圖查看原始價牌；不以線上價格代填。"),
                "availability_note": "目擊紀錄不代表今日仍有效或有庫存。",
                "source_url": url,
            }
            items.append(item)

    pdf_info = None
    if os.path.exists(pdf_path):
        data = open(pdf_path, "rb").read()
        pages = None
        try:
            out = subprocess.run(["pdfinfo", pdf_path], capture_output=True, text=True).stdout
            pages = int(re.search(r"Pages:\s+(\d+)", out).group(1))
        except Exception:  # noqa: BLE001
            pass
        pdf_info = {"file": os.path.basename(pdf_path), "sha256": hashlib.sha256(data).hexdigest(),
                    "size_bytes": len(data), "page_count": pages, "combined_page_offset": 0,
                    "note": "由 Chromium 自動列印的文章 PDF，存於本機暫存，不進 repo。"}

    notice = [f"來源為今購百科文章「{title}」，自動擷取正文圖片與圖說。"]
    if claimed is not None and claimed != len(items):
        notice.append(f"文章宣稱 {claimed} 項，實際收錄 {len(items)} 組有貨號圖說的商品；差異來自無圖說照片（原文標示尚未整理完畢）、"
                      "同組多商品或原文計數方式不同。")
    notice += issues
    out = {
        "source": "今購百科 Daybuy（自動擷取文章）",
        "event": "black-friday-2026" if "黑色購物節" in title else None,
        "human_verified": False,
        "source_url": url,
        "article_title": title,
        "source_files": [pdf_info] if pdf_info else [],
        "source_page_count": pdf_info["page_count"] if pdf_info else None,
        "observed_on": obs,
        "processed_at": processed.isoformat(),
        "article_claimed_item_count": claimed,
        "identified_product_group_count": len(items),
        "notice": " ".join(notice),
        "items": items,
        "excluded": excluded,
    }
    path = os.path.join(ROOT, "data", f"daybuy-{obs}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"wrote {os.path.relpath(path, ROOT)}: {len(items)} items (claimed {claimed}); {len(issues)} issues; work={a.work}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
