#!/usr/bin/env python3
"""從 data/*.json 產生 index.html。

用法：
  python3 tools/build_site.py                       # 自動選最新的 weekly / daybuy 資料
  python3 tools/build_site.py --weekly data/weekly-2026-11-09.json --daybuy data/daybuy-2026-11-14.json
  python3 tools/build_site.py --today 2026-11-14 --out /tmp/x.html

規則：
- 官方線上優惠與賣場目擊分開標示，依分類排列（同分類內先官方、後賣場）。
- ends_on 早於 --today 的項目視為過期，不放進本期頁面。
- 賣場目擊價格為 null 時顯示「請點圖看價牌」，不以線上價代填。
"""
import argparse
import datetime as dt
import glob
import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(ROOT, "tools", "templates")
TZ = dt.timezone(dt.timedelta(hours=8))

CATEGORIES = [
    "🥩 生鮮冷藏／冷凍", "🍪 食品零食", "☕ 飲料咖啡", "🧻 日用品清潔", "🧴 美妝個人護理",
    "💊 保健用品", "💻 3C家電", "🍳 廚房居家", "👕 服飾運動", "👶 母嬰兒童",
    "🚗 汽車用品", "🐶/🐱 寵物用品", "📦 其他",
]
STOCK_TEXT = {"inStock": "官網回報有庫存", "lowStock": "官網回報庫存偏低", "outOfStock": "官網回報缺貨"}
EXT = 'target="_blank" rel="noopener noreferrer"'


def e(s):
    return html.escape(str(s), quote=True)


def money(v):
    return f"NT${int(round(v)):,}"


def ymd(s):
    return s.replace("-", "/")


def md(s):
    d = dt.date.fromisoformat(s)
    return f"{d.month}/{d.day}"


def dtfmt(iso):
    t = dt.datetime.fromisoformat(iso).astimezone(TZ)
    return t.strftime("%Y/%m/%d %H:%M")


def latest(pattern):
    files = sorted(f for f in glob.glob(os.path.join(ROOT, "data", pattern))
                   if re.search(r"-\d{4}-\d{2}-\d{2}\.json$", f))
    return files[-1] if files else None


def expired(item, today):
    end = item.get("ends_on")
    return bool(end) and end < today


def official_card(it, w):
    checked = dtfmt(it.get("checked_at") or w["checked_at"])
    name = f'{e(it["product_name"])} #{e(it["item_no"])}'
    out = [f'<div class="card"><img src="{e(it["thumbnail"])}" data-full="{e(it["image"])}" width="190" height="160" '
           f'loading="lazy" alt="{e(it["product_name"])}"><div><div class="type official">官方線上優惠</div>'
           f'<div class="name">{name}</div>']
    if it.get("bulk_order"):
        out.append('<p class="small"><b>大宗整批規格｜價格為品名整組</b></p>')
    out.append(f'<div class="price"><span>原價 <del>{money(it["base_price"])}</del></span>'
               f'<span>折扣 {money(it["discount"])}</span><span class="sale">優惠價 {money(it["sale_price"])}</span></div>')
    if it.get("starts_on") or it.get("ends_on"):
        period = f'優惠期間：{ymd(it["starts_on"]) if it.get("starts_on") else "?"}～{ymd(it["ends_on"]) if it.get("ends_on") else "?"}。'
    else:
        period = "優惠期限請見官網。"
    limits = []
    if (it.get("min_order_quantity") or 1) > 1:
        limits.append(f'最低訂購 {it["min_order_quantity"]} 件')
    if (it.get("order_multiple") or 1) > 1:
        limits.append(f'以 {it["order_multiple"]} 件倍數訂購')
    if it.get("max_order_quantity"):
        limits.append(f'官網單次上限 {it["max_order_quantity"]} 件')
    out.append(f'<p class="small period">{period}{"；".join(limits)}</p>')
    stock = STOCK_TEXT.get(it.get("stock_status"), "官網庫存狀態未明")
    out.append(f'<p class="small stock-status"><b>{stock}</b>｜{checked} 查核，實際庫存以官網為準。</p>')
    out.append(f'<a class="source-link" href="{e(it["source_url"])}" {EXT}>查看官網商品與即時庫存</a></div></div>')
    return "".join(out)


def warehouse_card(it, d, src_index, week_end):
    obs = it["observed_on"]
    nos = it.get("item_nos") or [it["item_no"]]
    name = f'{e(it["product_name"])} ' + " / ".join(f"#{e(n)}" for n in nos)
    out = [f'<div class="card" data-channel="warehouse" data-item-no="{e(it["item_no"])}">'
           f'<img src="{e(it["thumbnail"])}" data-full="{e(it["image"])}" width="190" height="160" loading="lazy" '
           f'alt="{e(it["product_name"])} {md(obs)} 現場價牌"><div>'
           f'<div class="type hidden">{md(obs)} 賣場目擊｜今購非官方整理</div><div class="name">{name}</div>']
    if len(nos) > 1:
        out.append('<p class="small">同圖含多個規格，請依貨號確認各自價牌。</p>')
    if it.get("sale_price") is not None:
        price = []
        if it.get("caption_base_price") is not None:
            price.append(f'<span>原價 <del>{money(it["caption_base_price"])}</del></span>')
        if it.get("discount") is not None:
            price.append(f'<span>折價 {money(it["discount"])}</span>')
        unit = f'／{it["price_unit"]}' if it.get("price_unit") else ""
        price.append(f'<span class="sale">現場特價 {money(it["sale_price"])}{unit}</span>')
        src = "今購圖說，" if it.get("price_source") else ""
        out.append(f'<div class="price">{"".join(price)}</div><p class="small">（{src}以價牌照片為準）</p>')
    else:
        out.append('<div class="price"><span class="sale">現場價格／折扣：請點圖查看價牌</span></div>')
    if it.get("ends_on"):
        soon = f'（{md(it["ends_on"])} 截止）' if week_end and it["ends_on"] <= week_end else ""
        period = f'價牌優惠截止：{ymd(it["ends_on"])}{soon}；售完與分店條件以現場為準。'
    else:
        period = "優惠截止日未能可靠核實，請看價牌並向現場確認。"
    out.append(f'<p class="small period">目擊日期：{ymd(obs)}｜{period}</p>')
    out.append(f'<p class="small">{e(it["price_note"])} 目擊不代表即時庫存。</p>')
    if it.get("source_page_combined"):
        out.append(f'<p class="small">來源：使用者提供今購 PDF，合併第 {it["source_page_combined"]} 頁'
                   f'（第 {src_index.get(it.get("source_file"), 1)} 份第 {it.get("source_page_local")} 頁）。</p>')
    extra = it.get("extra_images") or []
    if extra:
        links = " ".join(f'<a href="{e(x["image"])}" target="_blank" rel="noopener">圖{k}</a>'
                         for k, x in enumerate(extra, 2))
        out.append(f'<p class="small">同組其他照片：{links}</p>')
    out.append(f'<a class="source-link" href="{e(it.get("source_url") or d["source_url"])}" {EXT}>查看原始文章</a></div></div>')
    return "".join(out)


def build(weekly_path, daybuy_path, today, site):
    w = json.load(open(weekly_path, encoding="utf-8"))
    d = json.load(open(daybuy_path, encoding="utf-8")) if daybuy_path else None
    off = [i for i in w["items"] if not expired(i, today)]
    wh = [i for i in (d["items"] if d else []) if not expired(i, today)]
    promos = [p for p in w.get("promotions", []) if not expired(p, today)]
    src_index = {f["file"]: n for n, f in enumerate((d or {}).get("source_files", []), 1)}

    cats = [c for c in CATEGORIES]
    for i in off + wh:
        if i["category"] not in cats:
            cats.append(i["category"])
    by = {c: ([], []) for c in cats}
    for i in off:
        by[i["category"]][0].append(i)
    for i in wh:
        by[i["category"]][1].append(i)
    cats = [c for c in cats if by[c][0] or by[c][1]]

    ws, we = w["week_start"], w["week_end"]
    period = f"{md(ws)}–{md(we)}"
    obs = md(d["observed_on"]) if d else None
    checked = dtfmt(w["checked_at"])
    n_out = sum(1 for i in off if i.get("stock_status") == "outOfStock")
    n_low = sum(1 for i in off if i.get("stock_status") == "lowStock")

    title_h1 = f"Costco 本週優惠｜{period} 官方" + (f"＋{obs} 賣場目擊" if wh else "")
    desc = (f"Costco 台灣 {period} 官方線上優惠與官網活動；" +
            (f"另含{obs}現場目擊價牌，現場與線上價分開標示。" if wh else "") +
            "提供價格、庫存與高清圖片。")
    head = ('<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta name="description" content="{e(desc)}"><title>Costco 本週優惠｜{ws[:4]}/{period}</title>'
            f'<style>{open(os.path.join(TPL, "style.css"), encoding="utf-8").read()}</style></head>')

    note = [f'<p><b>官方最新查核：{checked}（台灣時間）</b>｜{len(off)} 筆可核實線上優惠，{n_out} 筆缺貨、{n_low} 筆庫存偏低。'
            '庫存、售價與配送條件以官網結帳為準。</p>',
            f'<p>資料來源：<a href="{e(w["listing_url"])}" {EXT}>Costco 台灣官方優惠專區</a>及'
            f'<a href="https://www.costco.com.tw/" {EXT}>官方首頁活動</a>。<b>線上價格不代表賣場現場價</b>，'
            '價格依品名完整規格呈現，整批規格另有標示。同商品不同尺寸、度數或顏色依各自貨號記錄。</p>',
            '<p>本週為整理週期，未明示個別商品起迄日者不推定整週有效。點縮圖可開啟高清圖片。</p>']
    if d and wh:
        dropped = len(d["items"]) - len(wh)
        note.append(f'<p><b>{obs} 現場目擊：{len(wh)} 組價牌</b>，來自<a href="{e(d["source_url"])}" {EXT}>今購百科文章</a>'
                    '（<b>非官方整理</b>），已排除廣告與後段推薦文章。'
                    + (f'已移除 {dropped} 組價牌截止日已過的項目。' if dropped else '')
                    + '現場與線上價格分開；現場價格、限購條件請點圖看價牌，目擊不保證目前仍有效或有庫存。</p>')
    elif d:
        note.append(f'<p>{obs} 賣場目擊項目皆已過價牌截止日，本期不列出；請看<a href="{e(d["source_url"])}" {EXT}>今購原文</a>。</p>')
    for extra in site.get("extra_notes", []):
        note.append(f"<p>{extra}</p>")
    arch = " · ".join(f'<a href="{e(a["href"])}">{e(a["label"])}</a>' for a in site.get("archives", []))
    if arch:
        note.append(f"<p>歷史紀錄：{arch}。</p>")

    body = [f'<body><div class="wrap"><h1>{e(title_h1)}</h1><div class="note">{"".join(note)}</div>']
    if promos:
        lis = []
        for p in promos:
            if p.get("starts_on") and p.get("ends_on"):
                rng = f'（{p["starts_on"]}～{p["ends_on"]}）'
            elif p.get("ends_on"):
                rng = f'（截至 {p["ends_on"]}）'
            else:
                rng = "（個別期間以官網為準）"
            lis.append(f'<li><a href="{e(p["source_url"])}" {EXT}>{e(p["name"])}</a>{rng}：{e(p["summary"])}</li>')
        body.append('<section aria-labelledby="weekly-offers"><h2 id="weekly-offers">官網活動與優惠專區</h2>'
                    f'<ul class="offer-list">{"".join(lis)}</ul></section>')
    body.append('<nav class="nav" aria-label="商品分類">' +
                "".join(f'<a href="#{e(c)}">{e(c)} ({len(by[c][0]) + len(by[c][1])})</a>' for c in cats) + "</nav>")
    for c in cats:
        o, h = by[c]
        cards = [official_card(i, w) for i in o] + [warehouse_card(i, d, src_index, we) for i in h]
        body.append(f'<section aria-labelledby="{e(c)}"><h2 id="{e(c)}">{e(c)} <span class="small">共 {len(o) + len(h)} 筆</span></h2>'
                    + "".join(cards) + "</section>")
    foot = (f'本次核對官方優惠專區 {w.get("listing_item_count", len(w["items"]) + len(w.get("skipped", [])))} 個貨號，'
            f'收錄 {len(off)} 筆；{len(w.get("skipped", []))} 筆因需登入、多規格母商品、價格折扣不一致或商品不可用而略過。'
            '未收錄不代表沒有優惠。官網活動另外列示，不把滿件優惠誤算成單件售價。')
    if d and wh:
        foot += (f'另加入 {len(wh)} 組 {obs} 現場目擊，合計 {len(off) + len(wh)} 則資料；同貨號的線上與現場紀錄分開呈現。'
                 f'<a href="{os.path.relpath(daybuy_path, ROOT)}">查看現場圖片、頁碼與來源紀錄</a>。')
    foot += f'<a href="{os.path.relpath(weekly_path, ROOT)}">查看查核資料與略過原因</a>。'
    body.append(f'<p class="small">{foot}</p></div>')
    tail = open(os.path.join(TPL, "tail.html"), encoding="utf-8").read()
    return head + "".join(body) + tail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weekly")
    ap.add_argument("--daybuy")
    ap.add_argument("--today", default=dt.datetime.now(TZ).date().isoformat())
    ap.add_argument("--out", default=os.path.join(ROOT, "index.html"))
    a = ap.parse_args()
    weekly = a.weekly or latest("weekly-*.json")
    daybuy = a.daybuy or latest("daybuy-*.json")
    site = json.load(open(os.path.join(ROOT, "data", "site.json"), encoding="utf-8"))
    out = build(weekly, daybuy, a.today, site)
    open(a.out, "w", encoding="utf-8").write(out)
    print(f"wrote {a.out} from {os.path.relpath(weekly, ROOT)} + {daybuy and os.path.relpath(daybuy, ROOT)}", file=sys.stderr)


if __name__ == "__main__":
    main()
