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
from scrape_costco import api_category, fetch  # noqa: E402
from categorize import classify  # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=8))
LIST_URL = "https://www.daybuy.tw/costco/"
CAPTION = re.compile(
    r"^(?P<name>.*?)\s*(?P<codes>(?:#\s?\d{4,8}[\s/、]*)+)\s*"
    r"(?:原價[:：]\s*(?P<base>[\d,]+)\s*元?)?\s*(?:折價[:：]\s*(?P<disc>[\d,]+)\s*元?)?\s*"
    r"(?:特價[:：]\s*(?P<sale>[\d,]+)\s*元?)?", re.S)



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
    if code not in cache:
        cache[code] = classify(name, api_category(code), code=code)
    return cache[code]


def save_photo(url, full_path, thumb_path, full_size=1600, quality=85, crop=None):
    """存原圖（最長邊 full_size）與 480px 縮圖。url 可以是網址或本機圖檔（PDF 取出的照片）。
    crop＝(左, 上, 右, 下) 比例 0–1，只保留價牌那一塊。"""
    if os.path.isfile(url):
        with open(url, "rb") as f:
            raw = f.read()
    else:
        _, raw = fetch(urllib.parse.quote(url, safe=":/%?=&"))
    im = Image.open(io.BytesIO(raw))
    im = im.convert("RGB")
    if crop:
        W, H = im.size
        im = im.crop((round(crop[0] * W), round(crop[1] * H), round(crop[2] * W), round(crop[3] * H)))
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
    full = im.copy()
    full.thumbnail((full_size, full_size))
    full.save(full_path, "JPEG", quality=quality, optimize=True)
    t = im.copy()
    t.thumbnail((480, 480))
    t.save(thumb_path, "JPEG", quality=82, optimize=True)
    return full.size, os.path.getsize(full_path)


def build_record(nodes, *, title, url, obs, processed, source_files, source, how, full_size=1600):
    """正文節點（依閱讀順序的 {"img": ...} 與 {"text": ...}）→ daybuy 資料。網頁擷取與本機 PDF 共用。

    規則：只收「-優惠目擊情報-」（或「共有 N 項」）之後、有貨號圖說的照片；開頭、無圖說照片、文末推薦寫進 excluded。
    價格只取圖說轉錄的價牌數字，不用線上價代填；截止日一律 null，由人工核對價牌後補。
    """
    # 文章宣稱數：在「已公佈懶人包」清單中找本篇日期那行的「共收錄N項」
    claimed = None
    md = f"{int(obs[5:7])}/{int(obs[8:10])}"
    for n in nodes:
        t = n.get("text", "")
        m = re.search(r"共收錄\s*(\d+)\s*項", t)
        if m and md in t:
            claimed = int(m.group(1))

    # 第一組「照片＋品名 #貨號」。開頭說明只在它之前找：文章下方常有別篇文章的預覽
    # （例如 12/22 那篇的「共有 164 項」），不能拿來當本篇正文的起點或宣稱數。
    first_cap = next((i for i, n in enumerate(nodes)
                      if i > 0 and "img" in nodes[i - 1] and re.search(r"#\s?\d{4,8}", n.get("text", ""))), len(nodes))
    head = nodes[:first_cap]
    start = next((i for i, n in enumerate(head) if "優惠目擊情報-" in n.get("text", "")), None)
    if start is None:  # 一般週間目擊：開頭寫「共有 N 項特價商品」，之後是「照片＋品名 #貨號」
        start = next((i for i, n in enumerate(head) if re.search(r"共有\s*\d+\s*項", n.get("text", ""))), None)
    if start is None:
        start = next((i for i, n in enumerate(head) if re.search(r"原價[:：]", n.get("text", ""))), 0) - 1
    if start < 0:  # 週末「現場優惠情報」：無共有N項，開頭說明後直接是「照片＋品名 #貨號」
        start = first_cap - 1
        while start > 0 and "img" in nodes[start - 1]:
            start -= 1
        start -= 1
    if claimed is None:
        for n in head:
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
            pdf_ref = {}
            w = h = size = None
            for k, (_, im) in enumerate(pimgs):
                suffix = "" if k == 0 else f"-{k + 1}"
                fp = os.path.join(full_dir, f"{code}{suffix}.jpg")
                tp = os.path.join(thumb_dir, f"{code}{suffix}.jpg")
                try:
                    (iw, ih), isz = save_photo(im["img"], fp, tp, full_size, 85 if full_size >= 1600 else 78)
                except Exception as ex:  # noqa: BLE001
                    issues.append(f"#{code} 圖片下載失敗：{ex}")
                    continue
                if k == 0:
                    w, h, size = iw, ih, isz
                img_paths.append({"image": os.path.relpath(fp, ROOT), "thumbnail": os.path.relpath(tp, ROOT),
                                  "source_image_url": im.get("src", im["img"])})
                if k == 0 and "file" in im:  # PDF 來源：記錄檔名與頁碼
                    pdf_ref = {"source_file": im["file"], "source_page_local": im["page_local"],
                               "source_page_combined": im["page"]}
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
            item.update(pdf_ref)
            items.append(item)

    notice = [f"來源為今購百科文章「{title}」，{how}。"]
    if claimed is not None and claimed != len(items):
        notice.append(f"文章宣稱 {claimed} 項，實際收錄 {len(items)} 組有貨號圖說的商品；差異來自無圖說照片（原文標示尚未整理完畢）、"
                      "同組多商品或原文計數方式不同。")
    notice += issues
    out = {
        "source": source,
        "event": "black-friday-2026" if "黑色購物節" in title else None,
        "human_verified": False,
        "source_url": url,
        "article_title": title,
        "source_files": source_files,
        "source_page_count": sum(f.get("page_count") or 0 for f in source_files) or None,
        "observed_on": obs,
        "processed_at": processed.isoformat(),
        "article_claimed_item_count": claimed,
        "identified_product_group_count": len(items),
        "notice": " ".join(notice),
        "items": items,
        "excluded": excluded,
    }
    return out


def write_record(out):
    path = os.path.join(ROOT, "data", f"daybuy-{out['observed_on']}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path


def pdf_meta(pdf_path, note, offset=0):
    """PDF 檔名、SHA256、大小、頁數（PDF 本身不進 repo）。"""
    with open(pdf_path, "rb") as f:
        data = f.read()
    pages = None
    try:
        info = subprocess.run(["pdfinfo", pdf_path], capture_output=True, text=True).stdout
        pages = int(re.search(r"Pages:\s+(\d+)", info).group(1))
    except Exception:  # noqa: BLE001
        pass
    return {"file": os.path.basename(pdf_path), "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data), "page_count": pages, "combined_page_offset": offset, "note": note}


def already_processed(url):
    """同一篇文章已有資料檔就回傳檔名（避免覆蓋人工核對結果）。"""
    for f in sorted(os.listdir(os.path.join(ROOT, "data"))):
        if f.startswith("daybuy-") and f.endswith(".json"):
            try:
                if json.load(open(os.path.join(ROOT, "data", f), encoding="utf-8")).get("source_url") == url:
                    return f
            except Exception:  # noqa: BLE001
                pass
    return None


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
    done = already_processed(url)
    if done:
        print(f"{url} 已處理過（data/{done}），不覆蓋人工核對結果", file=sys.stderr)
        return
    os.makedirs(a.work, exist_ok=True)
    nodes_path = os.path.join(a.work, f"daybuy-{aid}.json")
    pdf_path = os.path.join(a.work, f"daybuy-{aid}.pdf")
    subprocess.run(["node", os.path.join(ROOT, "tools", "daybuy_render.js"), url, nodes_path, pdf_path], check=True)
    page = json.load(open(nodes_path, encoding="utf-8"))
    title = title or page["title"].split(" - ")[0]
    processed = now()
    obs = observed_date(title, processed.date())
    nodes = page["nodes"]

    pdf_info = pdf_meta(pdf_path, "由 Chromium 自動列印的文章 PDF，存於本機暫存，不進 repo。") if os.path.exists(pdf_path) else None
    out = build_record(nodes, title=title, url=url, obs=obs, processed=processed,
                       source_files=[pdf_info] if pdf_info else [], source="今購百科 Daybuy（自動擷取文章）",
                       how="自動擷取正文圖片與圖說", full_size=a.full_size)
    path = write_record(out)
    print(f"wrote {os.path.relpath(path, ROOT)}: {len(out['items'])} items (claimed {out['article_claimed_item_count']}); "
          f"work={a.work}", file=sys.stderr)


if __name__ == "__main__":
    main()
