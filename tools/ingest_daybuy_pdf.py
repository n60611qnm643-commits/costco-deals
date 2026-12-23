#!/usr/bin/env python3
"""讀本機的今購百科文章 PDF → data/daybuy-<目擊日>.json＋價牌照片（images/full、images/thumb）。

用法：
  python3 tools/ingest_daybuy_pdf.py 文章.pdf --url https://www.daybuy.tw/costco/290420/
  python3 tools/ingest_daybuy_pdf.py 上半.pdf 下半.pdf --url ... --date 2026-12-19   # 多份依給的順序合併頁碼
  python3 tools/ingest_daybuy_pdf.py 文章.pdf --url ... --force                     # 覆蓋尚未人工核對的同日資料

PDF 怎麼存：瀏覽器開今購文章，先捲到底讓照片全部載入，再「列印 → 另存為 PDF」。
原始 PDF 不進 repo（.gitignore 已排除 *.pdf）；資料裡只記檔名、SHA256、大小、頁數。

規則（跟 scrape_daybuy.py 共用 build_record）：
- 只收正文有貨號圖說的商品照片；封面、導覽、廣告、文末推薦、裝飾小圖寫進 excluded。
- 價格只取圖說轉錄的數字，不用線上價代填；看不到填 null，頁面顯示「請點圖看價牌」。
- 截止日一律 null：程式不判讀價牌文字，要人工核對後用 apply_daybuy_review.py 補上。
- 文章宣稱數與實際收錄數對不上時寫進 notice。
- 需要 poppler-utils（pdftohtml、pdfinfo）。
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from scrape_daybuy import TZ, already_processed, build_record, observed_date, pdf_meta, write_record  # noqa: E402

CODE_RE = re.compile(r"#\s?\d{4,8}")
PRICE_LINE_RE = re.compile(r"^(?:原價|折價|特價|優惠價|售價|限購|#\s?\d)")
URL_RE = re.compile(r"https?://(?:www\.)?daybuy\.tw/costco/\d+/?")
MIN_IMG = (80, 60)  # PDF 上小於這個大小（點）的圖當作圖示、分隔線等裝飾，不當商品照片
MARGIN = 28  # 頁首頁尾的範圍（點）
# 瀏覽器列印的頁首頁尾：日期時間（＋標題）、網址（＋頁碼）、單獨的頁碼。只丟掉這些，同位置的正文照收。
HEADER_RE = re.compile(r"^\s*(?:\d{1,4}/\d{1,2}/\d{1,4}[,\s]+(?:上午|下午)?\s*\d{1,2}:\d{2}|https?://\S+|\d+\s*/\s*\d+\s*$)")


def pdf_to_page_elements(pdf, work):
    """pdftohtml -xml：每頁的圖片與文字，含位置。圖片檔存在 work。"""
    os.makedirs(work, exist_ok=True)
    subprocess.run(["pdftohtml", "-xml", "-q", "-nodrm", "-zoom", "1", pdf, os.path.join(work, "p")],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(os.path.join(work, "p.xml"), encoding="utf-8", errors="replace") as f:
        raw = f.read()
    raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw)
    raw = re.sub(r"<!DOCTYPE[^>]*>", "", raw)
    root = ET.fromstring(raw)
    pages = []
    for pg in root.iter("page"):
        els = []
        for el in pg:
            top, left = float(el.get("top", 0)), float(el.get("left", 0))
            w, h = float(el.get("width", 0)), float(el.get("height", 0))
            if el.tag == "image":
                src = el.get("src")
                src = src if os.path.isabs(src) else os.path.join(work, os.path.basename(src))
                els.append({"kind": "img", "top": top, "left": left, "w": w, "h": h, "src": src})
            elif el.tag == "text":
                t = "".join(el.itertext())
                if t.strip():
                    els.append({"kind": "text", "top": top, "left": left, "w": w, "h": h, "text": t})
        pages.append({"number": int(pg.get("number")), "height": float(pg.get("height", 0)), "els": els})
    return pages


def lines_of(els):
    """同一行的文字片段：先依高度分行（top 差 4 點內算同一行），每行再依左右位置接起來。
    中英文字型基線略有不同，直接依 (top, left) 排序會把英文擠到行尾。"""
    texts = sorted((e for e in els if e["kind"] == "text"), key=lambda e: e["top"])
    rows = []
    for e in texts:
        if rows and abs(rows[-1][0]["top"] - e["top"]) <= 4:
            rows[-1].append(e)
        else:
            rows.append([e])
    lines = []
    for row in rows:
        row.sort(key=lambda e: e["left"])
        text, right = "", None
        for e in row:
            if right is not None and e["left"] - right > 2 and not text.endswith(" "):
                text += " "
            text += e["text"]
            right = e["left"] + e["w"]
        lines.append({"kind": "text", "top": min(e["top"] for e in row), "left": row[0]["left"], "right": right,
                      "h": max(e["h"] for e in row), "text": text})
    return lines


def file_sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def pdfs_to_nodes(pdfs, work):
    """多份 PDF → 依閱讀順序的節點（跟網頁擷取的格式相同），另回傳偵測到的網址、標題、排除紀錄。"""
    nodes, urls, excluded, offset = [], [], [], 0
    first_text = None
    for fi, pdf in enumerate(pdfs):
        name = os.path.basename(pdf)
        pages = pdf_to_page_elements(pdf, os.path.join(work, f"pdf{fi + 1}"))
        prev_sha = None
        for pg in pages:
            local = pg["number"]
            combined = offset + local
            body = []
            for e in pg["els"]:
                if e["kind"] == "img":
                    body.append(e)
            for ln in lines_of(pg["els"]):
                # 瀏覽器列印的頁首頁尾：記下網址後丟掉
                if (ln["top"] < MARGIN or ln["top"] > pg["height"] - MARGIN) and HEADER_RE.match(ln["text"]):
                    urls += URL_RE.findall(ln["text"])
                    continue
                body.append(ln)
            body.sort(key=lambda e: (e["top"], e["left"]))
            para = None
            for e in body:
                if e["kind"] == "img":
                    para = None
                    if e["w"] < MIN_IMG[0] or e["h"] < MIN_IMG[1] or not os.path.exists(e["src"]):
                        excluded.append({"source_file": name, "source_page_local": local,
                                         "reason": "裝飾小圖或無法取出的圖片，非商品照片。"})
                        continue
                    sha = file_sha(e["src"])
                    if sha == prev_sha and e["top"] < MARGIN * 3:
                        continue  # 跨頁被切成兩段的同一張照片
                    prev_sha = sha
                    nodes.append({"img": e["src"], "src": f"{name}#page={local}", "file": name,
                                  "page_local": local, "page": combined})
                    continue
                prev_sha = None
                urls += URL_RE.findall(e["text"])
                first_text = first_text or e["text"].strip()
                text = e["text"].strip()
                close = para and 0 <= e["top"] - para["bottom"] <= max(para["h"], e["h"]) * 0.9
                if close and CODE_RE.search(para["node"]["text"]) and not PRICE_LINE_RE.match(text):
                    close = False  # 圖說已有貨號：只再併價格行，不跟後面的說明、宣傳文字合在一起
                if close:
                    para["node"]["text"] += "\n" + text  # 同一段（換行的品名，或原價／折價／特價）
                    para["bottom"], para["h"] = e["top"] + e["h"], e["h"]
                else:
                    node = {"text": text, "file": name, "page_local": local, "page": combined}
                    nodes.append(node)
                    para = {"node": node, "bottom": e["top"] + e["h"], "h": e["h"]}
        offset += len(pages)
    return nodes, urls, first_text, excluded


def pdf_title(pdf):
    try:
        info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
        m = re.search(r"^Title:\s+(.+)$", info, re.M)
        return m.group(1).split(" - ")[0].strip() if m else None
    except Exception:  # noqa: BLE001
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdfs", nargs="+", help="本機 PDF，多份依給的順序合併")
    ap.add_argument("--url", help="今購原文網址；PDF 頁首頁尾有印網址時可省略")
    ap.add_argument("--title", help="文章標題；預設取 PDF 標題")
    ap.add_argument("--date", help="目擊日 YYYY-MM-DD；預設從標題判斷")
    ap.add_argument("--work", help="暫存資料夾（取出的圖片），預設自動建立後刪除")
    ap.add_argument("--full-size", type=int, default=1600)
    ap.add_argument("--force", action="store_true", help="覆蓋同日尚未人工核對的資料")
    a = ap.parse_args()

    for p in a.pdfs:
        if not os.path.isfile(p):
            sys.exit(f"找不到 PDF：{p}")
    for tool in ("pdftohtml", "pdfinfo"):
        if not shutil.which(tool):
            sys.exit(f"缺少 {tool}，請安裝 poppler-utils")
    work = a.work or tempfile.mkdtemp(prefix="daybuy-pdf-")
    try:
        nodes, urls, first_text, extra_excluded = pdfs_to_nodes(a.pdfs, work)
        url = a.url or (urls[0] if urls else None)
        if not url:
            sys.exit("PDF 裡找不到今購原文網址，請用 --url 指定（頁面要連回原文）")
        url = url if url.endswith("/") else url + "/"
        title = a.title or pdf_title(a.pdfs[0]) or re.split(r"\s+-\s+", first_text or "")[0] or None
        processed = dt.datetime.now(TZ).replace(microsecond=0)
        obs = a.date or observed_date(title or "", processed.date())
        if not any("img" in n for n in nodes):
            sys.exit("PDF 裡沒有取到照片：請確認存檔前已捲到底讓照片載入，或換一份 PDF")

        target = os.path.join(ROOT, "data", f"daybuy-{obs}.json")
        if os.path.exists(target):
            cur = json.load(open(target, encoding="utf-8"))
            if cur.get("human_verified"):
                sys.exit(f"data/daybuy-{obs}.json 已人工核對，不覆蓋")
            if not a.force:
                sys.exit(f"data/daybuy-{obs}.json 已存在；確定要用 PDF 重做請加 --force")
        else:
            done = already_processed(url)
            if done:
                sys.exit(f"{url} 已處理過（data/{done}），不覆蓋")

        files, offset = [], 0
        for p in a.pdfs:
            meta = pdf_meta(p, "使用者提供的本機 PDF，不進 repo。", offset)
            files.append(meta)
            offset += meta["page_count"] or 0
        out = build_record(nodes, title=title, url=url, obs=obs, processed=processed, source_files=files,
                           source="今購百科 Daybuy（本機 PDF）", how="由本機 PDF 擷取正文照片與圖說",
                           full_size=a.full_size)
        out["excluded"] += extra_excluded
        path = write_record(out)
        print(f"wrote {os.path.relpath(path, ROOT)}: {len(out['items'])} items "
              f"(claimed {out['article_claimed_item_count']}), {len(a.pdfs)} PDF / {offset} 頁", file=sys.stderr)
        print("下一步：人工核對價牌，填 tools/manual/daybuy-%s-verified.json 後執行 apply_daybuy_review.py" % obs,
              file=sys.stderr)
    finally:
        if not a.work:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
