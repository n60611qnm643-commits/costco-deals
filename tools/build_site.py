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


STOCK_PILL = {"inStock": ("in", "有庫存"), "lowStock": ("low", "庫存偏低"), "outOfStock": ("out", "缺貨")}


def cat_label(c):
    """分類名稱去掉前面的 emoji。"""
    return re.sub(r"^[^\w一-鿿]+", "", c).strip()


def short_range(a, b):
    if a and b:
        return f"{md(a)}–{md(b)}"
    if b:
        return f"至 {md(b)}"
    return None


def limits_text(it):
    lim = []
    if (it.get("min_order_quantity") or 1) > 1:
        lim.append(f'最低 {it["min_order_quantity"]} 件')
    if (it.get("order_multiple") or 1) > 1:
        lim.append(f'{it["order_multiple"]} 件倍數')
    if it.get("max_order_quantity") and it["max_order_quantity"] < 500:
        lim.append(f'限購 {it["max_order_quantity"]} 件')
    return "・".join(lim)


def price_tag(base, disc, sale, unit=""):
    if sale is None:
        return '<div class="tag"><span class="unknown">現場價格請點圖看價牌</span></div>'
    parts = ['<div class="tag">']
    if base is not None:
        parts.append(f'<span class="was num">{money(base)}</span>')
    if disc is not None:
        parts.append(f'<span class="less num">−{int(round(disc)):,}</span>')
    u = f'<small>／{e(unit)}</small>' if unit else ""
    parts.append(f'<span class="now num">{money(sale)}{u}</span></div>')
    return "".join(parts)


def search_text(*parts):
    return e(" ".join(str(p) for p in parts if p).lower())


def official_card(it, w):
    pill, stock = STOCK_PILL.get(it.get("stock_status"), ("na", "庫存未明"))
    rng = short_range(it.get("starts_on"), it.get("ends_on"))
    meta = [f"線上優惠 {rng}" if rng else "優惠期間見官網"]
    if limits_text(it):
        meta.append(limits_text(it))
    if it.get("bulk_order"):
        meta.append("大宗整批規格，價格為整組")
    stock_cls = " out" if pill == "out" else ""
    return (
        f'<article class="card online{stock_cls}" data-ch="online" data-stock="{pill}" '
        f'data-q="{search_text(it["product_name"], it["item_no"])}">'
        f'<div class="pic"><img src="{e(it["thumbnail"])}" data-full="{e(it["image"])}" loading="lazy" alt="{e(it["product_name"])}">'
        f'<span class="ch">線上</span><span class="off">省 {money(it["discount"])}</span></div>'
        f'<div class="body"><h3 class="name">{e(it["product_name"])}</h3><span class="sku">#{e(it["item_no"])}</span>'
        f'{price_tag(it["base_price"], it["discount"], it["sale_price"])}'
        f'<p class="meta">{"・".join(meta)}</p>'
        f'<div class="foot"><span class="pill {pill}">{stock}</span>'
        f'<a href="{e(it["source_url"])}" {EXT}>官網看商品 ↗</a></div></div></article>')


def group_card(g, w):
    vs = g["variants"]
    sales = [v["sale_price"] for v in vs]
    discs = [v["discount"] for v in vs]
    n_in = sum(v.get("stock_status") in ("inStock", "lowStock") for v in vs)
    lo, hi = min(sales), max(sales)
    price = money(lo) if lo == hi else f'{money(lo)} 起'
    save = money(min(discs)) if min(discs) == max(discs) else f'{money(min(discs))}–{int(max(discs)):,}'
    rng = {short_range(v.get("starts_on"), v.get("ends_on")) for v in vs} - {None}
    period = f"線上優惠 {'、'.join(sorted(rng))}" if rng else "優惠期間見官網"
    rows = []
    for v in vs:
        pill, stock = STOCK_PILL.get(v.get("stock_status"), ("na", "未明"))
        rows.append(
            f'<tr><td><img src="{e(v["thumbnail"])}" data-full="{e(v["image"])}" loading="lazy" alt="{e(v["product_name"])}"></td>'
            f'<td>{e(v["variant_label"])}</td><td>#{e(v["item_no"])}</td>'
            f'<td class="r num">{money(v["base_price"])}</td><td class="r save num">−{int(v["discount"]):,}</td>'
            f'<td class="r price">{money(v["sale_price"])}</td><td><span class="pill {pill}">{stock}</span></td>'
            f'<td><a href="{e(v["source_url"])}" {EXT}>官網 ↗</a></td></tr>')
    first = vs[0]
    all_out = n_in == 0
    q = search_text(g["model"], *[v["product_name"] for v in vs], *[v["item_no"] for v in vs])
    return (
        f'<article class="card online group{" out" if all_out else ""}" data-ch="online" '
        f'data-stock="{"out" if all_out else "in"}" data-q="{q}">'
        f'<div class="pic"><img src="{e(first["thumbnail"])}" data-full="{e(first["image"])}" loading="lazy" alt="{e(g["model"])}">'
        f'<span class="ch">線上・{len(vs)} 種規格</span><span class="off">省 {save}</span></div>'
        f'<div class="body"><h3 class="name">{e(g["model"])}</h3>'
        f'<div class="summary-line"><span class="from">{price}</span>'
        f'<span class="pill {"out" if all_out else "in"}">{n_in}/{len(vs)} 種有庫存</span></div>'
        f'<p class="meta">{period}・同型號不同規格，價格與庫存依各規格</p>'
        f'<details class="variants"{" open" if len(vs) <= 7 else ""}><summary>看全部 {len(vs)} 種規格</summary>'
        f'<div class="table-wrap"><table><thead><tr><th></th><th>規格</th><th>貨號</th><th class="r">原價</th>'
        f'<th class="r">折扣</th><th class="r">優惠價</th><th>庫存</th><th></th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div></details></div></article>')


def warehouse_card(it, d, src_index, week_end):
    obs = it["observed_on"]
    nos = it.get("item_nos") or [it["item_no"]]
    sku = " / ".join(f"#{e(n)}" for n in nos)
    meta = [f"{md(obs)} 賣場目擊"]
    meta.append(f'價牌至 {md(it["ends_on"])}' if it.get("ends_on") else "截止日未能核實")
    note = "價格來自今購圖說，" if it.get("price_source", "") and "圖說" in it.get("price_source", "") else (
        "價格由價牌照片判讀，" if it.get("price_source") else "")
    extra = it.get("extra_images") or []
    more = "".join(f' <a href="{e(x["image"])}" {EXT}>陳列照{k}</a>' for k, x in enumerate(extra, 1))
    save = f'<span class="off">省 {money(it["discount"])}</span>' if it.get("discount") else ""
    return (
        f'<article class="card store" data-ch="store" data-stock="na" data-item-no="{e(it["item_no"])}" '
        f'data-q="{search_text(it["product_name"], *nos)}">'
        f'<div class="pic"><img src="{e(it["thumbnail"])}" data-full="{e(it["image"])}" loading="lazy" '
        f'alt="{e(it["product_name"])} {md(obs)} 現場價牌"><span class="ch">賣場目擊</span>{save}</div>'
        f'<div class="body"><h3 class="name">{e(it["product_name"])}</h3><span class="sku">{sku}</span>'
        + ('<p class="meta">同張價牌含多個規格，請依貨號確認。</p>' if len(nos) > 1 else "")
        + price_tag(it.get("caption_base_price"), it.get("discount"), it.get("sale_price"), it.get("price_unit", ""))
        + f'<p class="meta">{"・".join(meta)}</p>'
        + (f'<p class="meta">{more.strip()}</p>' if more else "")
        + f'<div class="foot"><span class="pill na" title="{e(note)}以價牌照片為準">非官方・今購</span>'
        f'<a href="{e(it.get("source_url") or d["source_url"])}" {EXT}>原文 ↗</a></div></div></article>')


FILTER_JS = r"""
<script>
(() => {
  const q = document.querySelector('#q'), seg = document.querySelectorAll('.seg button'),
        instock = document.querySelector('#instock'), result = document.querySelector('#result');
  let ch = 'all';
  function apply() {
    const term = q.value.trim().toLowerCase();
    let shown = 0;
    document.querySelectorAll('section.cat').forEach(sec => {
      let n = 0;
      sec.querySelectorAll('.card').forEach(c => {
        const ok = (ch === 'all' || c.dataset.ch === ch) && (!term || c.dataset.q.includes(term)) &&
                   (!instock.checked || c.dataset.stock !== 'out');
        c.hidden = !ok; if (ok) n++;
      });
      sec.hidden = n === 0; shown += n;
      const cnt = sec.querySelector('h2 small'); if (cnt) cnt.textContent = n + ' 項';
    });
    result.textContent = '顯示 ' + shown + ' 項';
    document.querySelector('#none').hidden = shown !== 0;
  }
  seg.forEach(b => b.addEventListener('click', () => {
    seg.forEach(x => x.setAttribute('aria-pressed', String(x === b))); ch = b.dataset.ch; apply();
  }));
  q.addEventListener('input', apply); instock.addEventListener('change', apply);
  apply();
})();
</script>"""


def build(weekly_path, daybuy_path, today, site):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from grouping import group_items

    w = json.load(open(weekly_path, encoding="utf-8"))
    d = json.load(open(daybuy_path, encoding="utf-8")) if daybuy_path else None
    off = [i for i in w["items"] if not expired(i, today)]
    wh = [i for i in (d["items"] if d else []) if not expired(i, today)]
    promos = [p for p in w.get("promotions", []) if not expired(p, today)]
    src_index = {f["file"]: n for n, f in enumerate((d or {}).get("source_files", []), 1)}

    cats = list(CATEGORIES)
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

    desc = (f"Costco 台灣 {period} 官方線上優惠與官網活動；" +
            (f"另含{obs}現場目擊價牌，現場與線上價分開標示。" if wh else "") + "提供價格、庫存與高清圖片。")
    css = open(os.path.join(TPL, "site.css"), encoding="utf-8").read()
    head = ('<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="description" content="{e(desc)}"><title>Costco 本週優惠｜{ws[:4]}/{period}</title>'
            '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
            '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bitter:wght@500;700&family=Noto+Sans+TC:wght@400;700&display=swap">'
            f'<style>{css}</style></head>')

    # 頁首
    stats = [("online", len(off), "筆線上優惠"), ("bad", n_out, "筆缺貨"), ("", n_low, "筆庫存偏低")]
    if wh:
        stats.insert(1, ("store", len(wh), f"項 {obs} 賣場目擊"))
    stat_html = "".join(f'<div class="stat {c}"><b>{n}</b><span>{t}</span></div>' for c, n, t in stats)
    promo_html = ""
    if promos:
        cards = []
        for p in promos:
            if p.get("starts_on") and p.get("ends_on"):
                when = f'{md(p["starts_on"])} – {md(p["ends_on"])}' if p["starts_on"] != p["ends_on"] else f'僅 {md(p["ends_on"])}'
            elif p.get("ends_on"):
                when = f'至 {md(p["ends_on"])}'
            else:
                when = "期間以官網為準"
            cards.append(f'<div class="promo"><h3><a href="{e(p["source_url"])}" {EXT}>{e(p["name"])}</a></h3>'
                         f'<p class="when">{when}</p><p>{e(p["summary"])}</p></div>')
        promo_html = f'<div class="promos" aria-label="官網活動">{"".join(cards)}</div>'

    notes = [f'<p>官網資料：{checked} 查核 <a href="{e(w["listing_url"])}" {EXT}>Costco 台灣官方優惠專區</a>'
             f'與<a href="https://www.costco.com.tw/" {EXT}>官網首頁活動</a>。庫存、售價與配送條件以官網結帳為準；'
             '線上價不代表賣場價。沒有標明起迄日的商品不推定整週有效。</p>']
    if d and wh:
        dropped = len(d["items"]) - len(wh)
        notes.append(f'<p>賣場目擊：來自<a href="{e(d["source_url"])}" {EXT}>今購百科文章</a>（<b>非官方整理</b>），'
                     '價格與截止日以價牌照片為準，點圖可放大。目擊不保證目前仍有效或有庫存。'
                     + (f'已移除 {dropped} 項價牌截止日已過的項目。' if dropped else '') + '</p>')
    elif d:
        notes.append(f'<p>{obs} 賣場目擊項目皆已過價牌截止日，本期不列出；請看<a href="{e(d["source_url"])}" {EXT}>今購原文</a>。</p>')
    notes.append('<p>同型號只差尺寸、度數、坪數或顏色的商品合併成一張卡片，展開可看每個規格的價格與庫存。</p>')
    for extra in site.get("extra_notes", []):
        notes.append(f"<p>{extra}</p>")

    body = ['<body><header class="wrap masthead">'
            '<p class="eyebrow">COSTCO 台灣・每週優惠整理</p>'
            f'<h1>本週優惠 <span class="period">{ws[:4]}/{period}</span></h1>'
            f'<p class="updated">官網查核 {checked}' + (f'・賣場目擊 {ymd(d["observed_on"])}' if wh else '') + '</p>'
            f'<div class="stats">{stat_html}</div>{promo_html}'
            f'<details class="notes"><summary>資料來源與說明</summary>{"".join(notes)}</details></header>']

    chips = "".join(f'<a href="#cat-{k}">{e(cat_label(c))} {len(by[c][0]) + len(by[c][1])}</a>' for k, c in enumerate(cats))
    body.append(
        '<div class="toolbar"><div class="wrap"><div class="row">'
        '<input id="q" class="search" type="search" placeholder="搜尋品名或貨號" aria-label="搜尋品名或貨號">'
        '<div class="seg" role="group" aria-label="來源">'
        '<button type="button" data-ch="all" aria-pressed="true">全部</button>'
        '<button type="button" data-ch="online" aria-pressed="false">線上優惠</button>'
        '<button type="button" data-ch="store" aria-pressed="false">賣場目擊</button></div>'
        '<label class="check"><input id="instock" type="checkbox">隱藏缺貨</label>'
        '<span id="result" class="result" aria-live="polite"></span></div>'
        f'<nav class="chips" aria-label="商品分類">{chips}</nav></div></div>')

    body.append('<main class="wrap">')
    for k, c in enumerate(cats):
        o, h = by[c]
        cards = []
        grouped = group_items(o)
        cards += [group_card(g, w) for g in grouped if g.get("group")]
        cards += [official_card(g, w) for g in grouped if not g.get("group")]
        cards += [warehouse_card(i, d, src_index, we) for i in h]
        body.append(f'<section class="cat" id="cat-{k}" aria-labelledby="h-{k}">'
                    f'<h2 id="h-{k}">{e(cat_label(c))} <small>{len(cards)} 項</small></h2>'
                    f'<div class="grid">{"".join(cards)}</div></section>')
    body.append('<p id="none" class="empty" hidden>沒有符合的商品，換個關鍵字或切回「全部」。</p></main>')

    arch = " · ".join(f'<a href="{e(a["href"])}">{e(a["label"])}</a>' for a in site.get("archives", []))
    foot = (f'<p>本次核對官方優惠專區 {w.get("listing_item_count", len(w["items"]) + len(w.get("skipped", [])))} 個貨號，'
            f'收錄 {len(off)} 筆；{len(w.get("skipped", []))} 筆因需登入、多規格母商品或價格折扣不一致而略過，未收錄不代表沒有優惠。'
            f'<a href="{os.path.relpath(weekly_path, ROOT)}">查核資料與略過原因</a>'
            + (f'・<a href="{os.path.relpath(daybuy_path, ROOT)}">賣場圖片與來源紀錄</a>' if d and wh else "") + '</p>')
    if arch:
        foot += f'<p>歷史紀錄：{arch}</p>'
    body.append(f'<footer class="wrap">{foot}</footer>')
    tail = open(os.path.join(TPL, "tail.html"), encoding="utf-8").read()
    tail = tail.replace("</body>", FILTER_JS + "\n</body>", 1)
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
