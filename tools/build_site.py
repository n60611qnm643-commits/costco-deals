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
sys.path.insert(0, os.path.join(ROOT, "tools"))
from categorize import refine  # noqa: E402
TZ = dt.timezone(dt.timedelta(hours=8))

CATEGORIES = [
    "🥩 生鮮冷藏／冷凍", "🍪 食品零食", "☕ 飲料咖啡", "🧻 日用品清潔", "🧴 美妝個人護理",
    "💊 保健用品", "💻 3C家電", "🍳 廚房居家", "👕 服飾運動", "👶 母嬰兒童",
    "🚗 汽車用品", "🐶/🐱 寵物用品", "💍 珠寶手錶", "📦 其他",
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


def zhe(base, sale):
    """台灣習慣的折數：售價/原價 → 79折、8折。打85折以下才顯示貼紙。"""
    if not base or sale is None or sale >= base:
        return ""
    r = sale / base
    if r > 0.85:
        return ""
    n = int(r * 100 + 0.5)
    label = f"{n // 10}" if n % 10 == 0 else f"{n}"
    return f'<span class="zhe" aria-label="{label}折"><b>{label}</b>折</span>'


FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@300;500;600;700;800'
         '&family=Noto+Sans+TC:wght@400;500;700;900&display=swap">')
NAV = [("index.html", "本週優惠"), ("new.html", "新品推薦"), ("black-friday.html", "黑色購物節"), ("uniqlo.html", "UNIQLO 優惠")]
PAGES = {"index.html"}  # main() 依實際產生的頁面補上
TODAY = [None]
CAL = ('<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="12" rx="2" fill="none" stroke="currentColor"/>'
       '<path d="M1.5 6h13M5 1v3M11 1v3" stroke="currentColor"/></svg>')


def page_head(title, desc):
    css = open(os.path.join(TPL, "site.css"), encoding="utf-8").read()
    return ('<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="description" content="{e(desc)}"><title>{e(title)}</title>{FONTS}<style>{css}</style></head>')


def sitenav(active):
    tabs = "".join(f'<a class="tab" href="{h}"{" aria-current=\"page\"" if h == active else ""}>{t}</a>'
                   for h, t in NAV if h in PAGES)
    return f'<nav class="sitenav" aria-label="網站分頁"><div class="wrap"><a class="brand" href="index.html">DEALS NOTE</a>{tabs}</div></nav>'


def when_row(label, value, end=None, soft=False):
    """優惠期間列：放在價格正下方。剩 2 天內到期改成紅色提醒。"""
    cls = " soft" if soft else ""
    if end and TODAY[0] and not soft:
        left = (dt.date.fromisoformat(end) - dt.date.fromisoformat(TODAY[0])).days
        if 0 <= left <= 2:
            cls = " urgent"
            value += "・今天截止" if left == 0 else f"・剩 {left} 天"
    return f'<p class="when-row{cls}">{CAL}<span>{e(label)}</span><b>{e(value)}</b></p>'


def search_text(*parts):
    return e(" ".join(str(p) for p in parts if p).lower())


def official_card(it, w):
    pill, stock = STOCK_PILL.get(it.get("stock_status"), ("na", "庫存未明"))
    rng = short_range(it.get("starts_on"), it.get("ends_on"))
    when = when_row("線上優惠", rng, it.get("ends_on")) if rng else when_row("優惠期間", "見官網", soft=True)
    meta = []
    if limits_text(it):
        meta.append(limits_text(it))
    if it.get("bulk_order"):
        meta.append("大宗整批規格，價格為整組")
    stock_cls = " out" if pill == "out" else ""
    return (
        f'<article class="card online{stock_cls}" id="i-{e(it["item_no"])}" data-ch="online" data-stock="{pill}" '
        f'data-q="{search_text(it["product_name"], it["item_no"])}">'
        f'<div class="pic"><img src="{e(it["thumbnail"])}" data-full="{e(it["image"])}" loading="lazy" alt="{e(it["product_name"])}">'
        f'<span class="ch">線上</span><span class="off">省 {money(it["discount"])}</span>{zhe(it["base_price"], it["sale_price"])}</div>'
        f'<div class="body"><h3 class="name">{e(it["product_name"])}</h3><span class="sku">#{e(it["item_no"])}</span>'
        f'{price_tag(it["base_price"], it["discount"], it["sale_price"])}{when}'
        + (f'<p class="meta">{"・".join(meta)}</p>' if meta else "")
        + f'<div class="foot"><span class="pill {pill}">{stock}</span>'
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
    ends = sorted({v.get("ends_on") for v in vs} - {None})
    period = when_row("線上優惠", "、".join(sorted(rng)), ends[0] if ends else None) if rng else when_row("優惠期間", "見官網", soft=True)
    rows = []
    for v in vs:
        pill, stock = STOCK_PILL.get(v.get("stock_status"), ("na", "未明"))
        rows.append(
            f'<tr id="i-{e(v["item_no"])}"><td><img src="{e(v["thumbnail"])}" data-full="{e(v["image"])}" loading="lazy" alt="{e(v["product_name"])}"></td>'
            f'<td>{e(v["variant_label"])}</td><td>#{e(v["item_no"])}</td>'
            f'<td class="r num">{money(v["base_price"])}</td><td class="r save num">−{int(v["discount"]):,}</td>'
            f'<td class="r price">{money(v["sale_price"])}</td><td><span class="pill {pill}">{stock}</span></td>'
            f'<td><a href="{e(v["source_url"])}" {EXT}>官網 ↗</a></td></tr>')
    first = vs[0]
    all_out = n_in == 0
    q = search_text(g["model"], *[v["product_name"] for v in vs], *[v["item_no"] for v in vs])
    return (
        f'<article class="card online group{" out" if all_out else ""}" id="g-{e(first["item_no"])}" data-ch="online" '
        f'data-stock="{"out" if all_out else "in"}" data-q="{q}">'
        f'<div class="pic"><img src="{e(first["thumbnail"])}" data-full="{e(first["image"])}" loading="lazy" alt="{e(g["model"])}">'
        f'<span class="ch">線上・{len(vs)} 種規格</span><span class="off">省 {save}</span></div>'
        f'<div class="body"><h3 class="name">{e(g["model"])}</h3>'
        f'<div class="summary-line"><span class="from">{price}</span>'
        f'<span class="pill {"out" if all_out else "in"}">{n_in}/{len(vs)} 種有庫存</span></div>'
        f'{period}<p class="meta">同型號不同規格，價格與庫存依各規格</p>'
        f'<details class="variants"{" open" if len(vs) <= 7 else ""}><summary>看全部 {len(vs)} 種規格</summary>'
        f'<div class="table-wrap"><table><thead><tr><th></th><th>規格</th><th>貨號</th><th class="r">原價</th>'
        f'<th class="r">折扣</th><th class="r">優惠價</th><th>庫存</th><th></th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div></details></div></article>')


def warehouse_card(it, d, src_index, week_end, bf=False):
    obs = it["observed_on"]
    nos = it.get("item_nos") or [it["item_no"]]
    sku = " / ".join(f"#{e(n)}" for n in nos)
    seen = it.get("seen_days") or [obs]
    meta = [("目擊 " + "、".join(md(x) for x in seen)) if bf else f"{md(obs)} 賣場目擊"]
    when = (when_row("價牌優惠至", md(it["ends_on"]), it["ends_on"]) if it.get("ends_on")
            else when_row("優惠期間", "價牌未標示，以現場為準", soft=True))
    note = "價格來自今購圖說，" if it.get("price_source", "") and "圖說" in it.get("price_source", "") else (
        "價格由價牌照片判讀，" if it.get("price_source") else "")
    extra = it.get("extra_images") or []
    more = "".join(f' <a href="{e(x["image"])}" {EXT}>陳列照{k}</a>' for k, x in enumerate(extra, 1))
    save = f'<span class="off">省 {money(it["discount"])}</span>' if it.get("discount") else ""
    return (
        f'<article class="card store" id="i-{e(it["item_no"])}" data-ch="store" data-stock="na" data-item-no="{e(it["item_no"])}" '
        f'data-days="{" ".join(seen)}" data-verified="{1 if it.get("_verified", True) else 0}" '
        f'data-q="{search_text(it["product_name"], *nos)}">'
        f'<div class="pic"><img src="{e(it["thumbnail"])}" data-full="{e(it["image"])}" loading="lazy" '
        f'alt="{e(it["product_name"])} {md(obs)} 現場價牌"><span class="ch">{"黑五目擊" if bf else "賣場目擊"}</span>{save}{zhe(it.get("caption_base_price"), it.get("sale_price"))}</div>'
        f'<div class="body"><h3 class="name">{e(it["product_name"])}</h3><span class="sku">{sku}</span>'
        + ('<p class="meta">同張價牌含多個規格，請依貨號確認。</p>' if len(nos) > 1 else "")
        + price_tag(it.get("caption_base_price"), it.get("discount"), it.get("sale_price"), it.get("price_unit", ""))
        + when + f'<p class="meta">{"・".join(meta)}</p>'
        + (f'<p class="meta">{more.strip()}</p>' if more else "")
        + f'<div class="foot"><span class="pill {"na" if it.get("_verified", True) else "low"}" title="{e(note)}以價牌照片為準">'
        + ("非官方・今購" if it.get("_verified", True) else "未人工核對") + '</span>'
        f'<a href="{e(it.get("source_url") or d["source_url"])}" {EXT}>原文 ↗</a></div></div></article>')


FILTER_JS = r"""
<script>
(() => {
  const q = document.querySelector('#q'), instock = document.querySelector('#instock'),
        verified = document.querySelector('#verified'), fresh = document.querySelector('#fresh'), saleonly = document.querySelector('#saleonly'), limited = document.querySelector('#limited'), result = document.querySelector('#result');
  const chBtns = document.querySelectorAll('#seg-ch button'), dayBtns = document.querySelectorAll('#seg-day button');
  let ch = 'all', day = 'all';
  const likedOnly = () => { const x = document.querySelector('#likedonly'); return x && x.checked; };
  function apply() {
    const term = q.value.trim().toLowerCase();
    let shown = 0;
    document.querySelectorAll('section.cat').forEach(sec => {
      let n = 0;
      sec.querySelectorAll('.card').forEach(c => {
        const ok = (ch === 'all' || (' ' + c.dataset.ch + ' ').includes(' ' + ch + ' ')) && (!term || c.dataset.q.includes(term)) &&
                   (day === 'all' || (c.dataset.days || '').split(' ').includes(day)) &&
                   (!verified || !verified.checked || c.dataset.verified === '1') &&
                   (!fresh || !fresh.checked || c.dataset.fresh === '1') &&
                   (!saleonly || !saleonly.checked || c.dataset.sale === '1') &&
                   (!limited || !limited.checked || c.dataset.limited === '1') &&
                   (!instock || !instock.checked || c.dataset.stock !== 'out') &&
                   (!likedOnly() || c.dataset.liked === '1');
        c.hidden = !ok; if (ok) n++;
      });
      sec.hidden = n === 0; shown += n;
      const cnt = sec.querySelector('h2 small'); if (cnt) cnt.textContent = n + ' 項';
    });
    result.textContent = '顯示 ' + shown + ' 項';
    document.querySelector('#none').hidden = shown !== 0;
  }
  chBtns.forEach(b => b.addEventListener('click', () => {
    chBtns.forEach(x => x.setAttribute('aria-pressed', String(x === b))); ch = b.dataset.ch; apply();
  }));
  dayBtns.forEach(b => b.addEventListener('click', () => {
    dayBtns.forEach(x => x.setAttribute('aria-pressed', String(x === b))); day = b.dataset.day; apply();
  }));
  q.addEventListener('input', apply);
  [instock, verified, fresh, saleonly, limited].forEach(x => x && x.addEventListener('change', apply));
  function reveal() {
    const t = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (!t) return;
    const d = t.closest('details'); if (d) d.open = true;
    if (t.closest('[hidden]')) {
      q.value = ''; if (chBtns[0]) chBtns[0].click(); if (dayBtns[0]) dayBtns[0].click();
      if (instock) instock.checked = false; if (verified) verified.checked = false; apply();
    }
    t.classList.add('flash'); setTimeout(() => t.classList.remove('flash'), 1600);
    t.scrollIntoView({ block: 'center' });
  }
  window.addEventListener('hashchange', reveal);
  window.dealsApply = apply;
  apply();
})();
</script>"""


RECO_JS = open(os.path.join(TPL, "reco.js"), encoding="utf-8").read()
FILTER_JS = FILTER_JS + "\n<script>\n" + RECO_JS + "\n</script>"


BF_END = "2026-12-06"
MAX_AGE_DAYS = 14  # 只採用最近兩週內看到或查核的資料，超過就不放上網站


def cutoff(today):
    return (dt.date.fromisoformat(today) - dt.timedelta(days=MAX_AGE_DAYS)).isoformat()


def fresh_enough(date_str, today):
    return bool(date_str) and date_str[:10] >= cutoff(today)


def merge_bf(bf_days, today):
    """黑五各天目擊合併：同貨號保留最新一天的資料，記下所有目擊日期。"""
    merged = {}
    for day in sorted(bf_days, key=lambda x: x["observed_on"]):
        if not fresh_enough(day["observed_on"], today):
            continue
        for i in day["items"]:
            prev = merged.get(i["item_no"])
            rec = dict(i, _verified=bool(day.get("human_verified")))
            if prev and prev["_verified"] and not rec["_verified"] and prev.get("sale_price") == rec.get("sale_price"):
                rec = dict(prev)  # 價格相同時保留已人工核對的那筆（照片、截止日較可靠）
            elif prev and prev["_verified"] and not rec["_verified"] and not rec.get("ends_on") and prev.get("ends_on"):
                rec["ends_on"] = prev["ends_on"]  # 自動擷取讀不到截止日時，沿用人工核對讀到的價牌截止日
                rec["date_note"] = "截止日沿用先前人工核對的價牌。"
            rec["seen_days"] = sorted(set((prev or {}).get("seen_days", []) + [day["observed_on"]]))
            merged[i["item_no"]] = rec
    live = []
    for i in merged.values():
        end = i.get("ends_on") or BF_END
        if end >= today:
            live.append(i)
    live.sort(key=lambda i: (i["seen_days"][-1], i["item_no"]), reverse=True)
    return live, len(merged)


def bf_banner(bf_days, today):
    live, _ = merge_bf(bf_days, today)
    if not live:
        return ""
    n_days = len(bf_days)
    return ('<a class="bf-banner" href="black-friday.html"><span class="bf-tag">BLACK FRIDAY</span>'
            f'<b>黑色購物節賣場目擊 <span class="num">{len(live)}</span> 項</b>'
            f'<span>彙整今購 {n_days} 天目擊文章，可依日期篩選・活動至 {md(BF_END)}</span><i>看全部 →</i></a>')


def build_bf(bf_days, today, site, w):
    """黑色購物節專頁：彙整所有天數的賣場目擊。"""
    live, n_raw = merge_bf(bf_days, today)
    days = sorted(bf_days, key=lambda x: x["observed_on"])
    cats = list(CATEGORIES)
    for i in live:
        if i["category"] not in cats:
            cats.append(i["category"])
    by = {c: [i for i in live if i["category"] == c] for c in cats}
    cats = [c for c in cats if by[c]]
    n_ver = sum(1 for i in live if i["_verified"])
    first, last = days[0]["observed_on"], days[-1]["observed_on"]
    head = page_head("Costco 黑色購物節目擊｜2026", f"Costco 台灣 2026 黑色購物節賣場目擊價牌彙整（{md(first)}–{md(last)}），可依日期與分類篩選。")
    stats = (f'<div class="stat store"><b>{len(live)}</b><span>項黑五目擊</span></div>'
             f'<div class="stat online"><b>{len(days)}</b><span>天目擊文章</span></div>'
             f'<div class="stat"><b>{n_ver}</b><span>項已人工核對價牌</span></div>'
             f'<div class="stat bad"><b>{md(BF_END)}</b><span>活動最後一天</span></div>')
    links = "、".join(f'<a href="{e(x["source_url"])}" {EXT}>{md(x["observed_on"])}</a>' for x in days)
    ver_days = "、".join(md(x["observed_on"]) for x in days if x.get("human_verified")) or "無"
    notes = (f'<p>資料來源：今購百科黑色購物節目擊文章（{links}），<b>非官方整理</b>。同一貨號在多天出現時，以最新一天的價格為準，卡片上列出所有目擊日期。</p>'
             f'<p>{ver_days} 這幾天已逐張對照價牌照片人工核對；其他天數為自動擷取今購圖說，卡片標示「未人工核對」，價格請點圖以價牌為準。</p>'
             f'<p>價牌截止日已過的項目會自動移除；沒有標示截止日的項目，顯示到黑色購物節結束（{md(BF_END)}）。目擊不保證目前仍有效或有庫存。</p>')
    day_btns = '<button type="button" data-day="all" aria-pressed="true">全部日期</button>' + "".join(
        f'<button type="button" data-day="{x["observed_on"]}" aria-pressed="false">{md(x["observed_on"])}'
        + ('<small> ✓</small>' if x.get("human_verified") else '') + '</button>' for x in days)
    chips = "".join(f'<a href="#cat-{k}" style="--c:var(--c{k % 8})"><i></i>{e(cat_label(c))} <b>{len(by[c])}</b></a>' for k, c in enumerate(cats))
    body = ['<body class="bf">' + sitenav("black-friday.html") + '<header class="hero bf-hero"><div class="wrap hero-in">'
            '<div class="hero-text"><p class="eyebrow">COSTCO 台灣・黑色購物節</p>'
            f'<h1>BLACK FRIDAY<br><span class="period num">2026/{md(first)}–{md(BF_END)}</span></h1>'
            f'<p class="updated">彙整 {len(days)} 天今購目擊・最新 {ymd(last)}・<a href="index.html">回本週優惠</a></p></div>'
            f'<div class="burst" aria-label="共 {len(live)} 項"><span class="num">{len(live)}</span>項目擊</div></div></header>'
            f'<div class="wrap intro"><div class="stats">{stats}</div>'
            f'<details class="notes"><summary>資料來源與說明</summary>{notes}</details></div>'
            '<div class="toolbar"><div class="wrap"><div class="row">'
            '<input id="q" class="search" type="search" placeholder="搜尋品名或貨號" aria-label="搜尋品名或貨號">'
            '<label class="check"><input id="verified" type="checkbox">只看已核對價牌</label>'
            '<span id="result" class="result" aria-live="polite"></span></div>'
            f'<div class="seg days" id="seg-day" role="group" aria-label="目擊日期">{day_btns}</div>'
            f'<nav class="chips" aria-label="商品分類">{chips}</nav></div></div><main class="wrap">']
    for k, c in enumerate(cats):
        cards = [warehouse_card(i, days[-1], {}, None, bf=True) for i in by[c]]
        body.append(f'<section class="cat" id="cat-{k}" aria-labelledby="h-{k}" style="--c:var(--c{k % 8})">'
                    f'<h2 id="h-{k}">{e(cat_label(c))} <small>{len(cards)} 項</small></h2>'
                    f'<div class="grid">{"".join(cards)}</div></section>')
    body.append('<p id="none" class="empty" hidden>沒有符合的商品，換個關鍵字或日期。</p></main>')
    dropped = n_raw - len(live)
    files = "・".join(f'<a href="data/daybuy-{x["observed_on"]}.json">{md(x["observed_on"])}</a>' for x in days)
    body.append(f'<footer class="wrap"><p>共整理 {n_raw} 項不重複商品'
                + (f'，其中 {dropped} 項價牌截止日已過而移除' if dropped else '')
                + f'。來源紀錄：{files}。<a href="index.html">回本週優惠</a></p></footer>')
    tail = open(os.path.join(TPL, "tail.html"), encoding="utf-8").read().replace("</body>", FILTER_JS + "\n</body>", 1)
    return head + "".join(body) + tail


def new_card(it):
    pill, stock = STOCK_PILL.get(it.get("stock_status"), ("na", "庫存未明"))
    if it.get("price_hidden"):
        price = '<div class="tag"><span class="unknown">登入官網才顯示價格</span></div>'
    elif it.get("on_sale"):
        price = price_tag(it.get("base_price"), it.get("discount"), it.get("sale_price"))
    else:
        frm = "起" if it.get("is_variant_parent") and it.get("price_max") and it["price_max"] != it["sale_price"] else ""
        price = (f'<div class="tag"><span class="now num">{money(it["sale_price"])}'
                 + (f'<small> {frm}</small>' if frm else '') + '</span></div>') if it.get("sale_price") is not None else ""
    meta = []
    when = ""
    if it.get("on_sale"):
        rng = short_range(it.get("starts_on"), it.get("ends_on"))
        when = when_row("新品特價", rng, it.get("ends_on")) if rng else when_row("新品特價", "期間見官網", soft=True)
    if it.get("is_variant_parent"):
        meta.append("多種規格，價格依規格")
    if it.get("online_only"):
        meta.append("網路獨家")
    fresh = it.get("first_seen") and it["first_seen"] == it.get("_today")
    flags = (" fresh" if fresh else "") + (" sale" if it.get("on_sale") else "")
    tag = '<span class="ch">本週新上架</span>' if fresh else '<span class="ch">NEW</span>'
    off = f'<span class="off">省 {money(it["discount"])}</span>' if it.get("on_sale") and it.get("discount") else ""
    img = e(it["image"]) if it.get("image") else ""
    return (
        f'<article class="card newp{flags}{" out" if pill == "out" else ""}" id="i-{e(it["item_no"])}" data-ch="online" data-sale="{1 if it.get("on_sale") else 0}" '
        f'data-stock="{pill}" data-fresh="{1 if fresh else 0}" data-q="{search_text(it["product_name"], it["item_no"])}">'
        f'<div class="pic"><img src="{img}" data-full="{img}" loading="lazy" alt="{e(it["product_name"])}">{tag}{off}'
        f'{zhe(it.get("base_price"), it.get("sale_price")) if it.get("on_sale") else ""}</div>'
        f'<div class="body"><h3 class="name">{e(it["product_name"])}</h3><span class="sku">#{e(it["item_no"])}</span>'
        f'{price}{when}' + (f'<p class="meta">{"・".join(meta)}</p>' if meta else "")
        + f'<div class="foot"><span class="pill {pill}">{stock}</span>'
        f'<a href="{e(it["source_url"])}" {EXT}>官網看商品 ↗</a></div></div></article>')


def storenew_card(it):
    img = e(it["image"]) if it.get("image") else ""
    unit = it.get("price_unit") or ""
    price = (f'<div class="tag"><span class="now num">{money(it["sale_price"])}'
             + (f'<small>／{e(unit)}</small>' if unit else '') + '</span></div>') if it.get("sale_price") is not None else \
        '<div class="tag"><span class="unknown">價格請看今購原文</span></div>'
    spec = "・".join(x for x in (it.get("specification"), it.get("quantity")) if x)
    sku = f'#{e(it["item_no"])}' if it.get("item_no") else "（無貨號）"
    return (
        f'<article class="card newp store-new" id="d-{it["post_id"]}" data-ch="store" data-sale="0" data-stock="na" '
        f'data-q="{search_text(it["product_name"], it.get("item_no"))}">'
        f'<div class="pic"><img src="{img}" data-full="{img}" loading="lazy" alt="{e(it["product_name"])}">'
        f'<span class="ch">賣場新品</span></div>'
        f'<div class="body"><h3 class="name">{e(it["product_name"])}</h3><span class="sku">{sku}</span>{price}'
        + when_row("賣場目擊", md(it["sighted_on"]), soft=True)
        + (f'<p class="meta">{e(spec)}</p>' if spec else '')
        + (f'<p class="meta desc">{e(it["description"])}</p>' if it.get("description") else '')
        + f'<div class="foot"><span class="pill na">非官方・今購</span>'
        f'<a href="{e(it["source_url"])}" {EXT}>原文 ↗</a></div></div></article>')


def new_banner(nd, sn=None):
    n_sale = sum(1 for i in nd["items"] if i.get("on_sale"))
    n_fresh = sum(1 for i in nd["items"] if i.get("first_seen") == nd["checked_at"][:10] and nd.get("previous_file"))
    n_store = len(sn["items"]) if sn else 0
    sub = (f'官網 {len(nd["items"])} 項（{n_sale} 項同時特價）' + (f'＋今購賣場新品 {n_store} 項' if n_store else '')
           + (f'・本週新上架 {n_fresh} 項' if n_fresh else ''))
    return ('<a class="bf-banner new-banner" href="new.html"><span class="bf-tag">NEW</span>'
            f'<b>新品推薦 <span class="num">{len(nd["items"]) + n_store}</span> 項</b>'
            f'<span>{sub}・{dtfmt(nd["checked_at"])} 查核</span><i>看新品 →</i></a>')


def build_new(nd, site, sn=None, today=None):
    today = nd["checked_at"][:10]
    items = [dict(i, _today=today if nd.get("previous_file") else None) for i in nd["items"]]
    store = [i for i in (sn or {}).get("items", []) if fresh_enough(i.get("sighted_on"), today or nd["checked_at"][:10])]
    cats = list(CATEGORIES)
    for i in items + store:
        if i["category"] not in cats:
            cats.append(i["category"])
    by = {c: [i for i in items if i["category"] == c] for c in cats}
    by_s = {c: [i for i in store if i["category"] == c] for c in cats}
    cats = [c for c in cats if by[c] or by_s[c]]
    n_sale = sum(1 for i in items if i.get("on_sale"))
    n_fresh = sum(1 for i in items if i.get("_today") and i.get("first_seen") == today)
    n_out = sum(1 for i in items if i.get("stock_status") == "outOfStock")
    head = page_head("Costco 新品推薦", f"Costco 台灣官網新品推薦 {len(items)} 項與今購賣場新品 {len(store)} 項，含新品特價與庫存，{ymd(today)} 查核。")
    stats = (f'<div class="stat online"><b>{len(items)}</b><span>項官網新品</span></div>'
             + (f'<div class="stat store"><b>{len(store)}</b><span>項今購賣場新品</span></div>' if store else '')
             + f'<div class="stat"><b>{n_sale}</b><span>項新品同時特價</span></div>'
             + (f'<div class="stat"><b>{n_fresh}</b><span>項本週新上架</span></div>' if nd.get("previous_file") else '')
             + f'<div class="stat bad"><b>{n_out}</b><span>項官網缺貨</span></div>')
    notes = (f'<p>資料來源：<a href="{e(nd["listing_url"])}" {EXT}>Costco 台灣官網新品推薦</a>，{dtfmt(nd["checked_at"])} 查核，'
             '依官網預設順序排列。價格、庫存以官網為準；多規格商品顯示最低價，需登入才顯示價格的不列價格。</p>'
             + ('<p>「本週新上架」是跟上一次整理比對後，這次第一次出現在新品清單的商品。</p>' if nd.get("previous_file")
                else '<p>這是第一次整理新品，下週起會標出新上架的商品。</p>')
             + (f'<p>賣場新品：今購百科 {md(sn["since"])} 起在賣場看到並發文的單品（<b>非官方整理</b>），依發文日期排列，'
                '價格為今購整理的賣場標價，請以現場價牌為準。同一商品可能同時出現在官網新品與賣場新品，價格可能不同。</p>' if store else ''))
    seg = ('<div class="seg" id="seg-ch" role="group" aria-label="來源">'
           '<button type="button" data-ch="all" aria-pressed="true">全部新品</button>'
           '<button type="button" data-ch="online" aria-pressed="false">官網新品</button>'
           + ('<button type="button" data-ch="store" aria-pressed="false">賣場新品</button>' if store else '')
           + '</div><label class="check"><input id="saleonly" type="checkbox">只看新品特價</label>')
    fresh_box = ('<label class="check"><input id="fresh" type="checkbox">只看本週新上架</label>' if n_fresh else '')
    chips = "".join(f'<a href="#cat-{k}" style="--c:var(--c{k % 8})"><i></i>{e(cat_label(c))} <b>{len(by[c])}</b></a>' for k, c in enumerate(cats))
    body = ['<body class="newpage">' + sitenav("new.html") + '<header class="hero new-hero"><div class="wrap hero-in">'
            '<div class="hero-text"><p class="eyebrow">COSTCO 台灣・官網＋賣場新品</p>'
            f'<h1>新品推薦<br><span class="period num">{ymd(today)}</span></h1>'
            f'<p class="updated">{dtfmt(nd["checked_at"])} 查核・<a href="index.html">回本週優惠</a></p></div>'
            f'<div class="burst" aria-label="共 {len(items) + len(store)} 項"><span class="num">{len(items) + len(store)}</span>項新品</div></div></header>'
            f'<div class="wrap intro"><div class="stats">{stats}</div>'
            f'<details class="notes"><summary>資料來源與說明</summary>{notes}</details></div>'
            '<div class="toolbar"><div class="wrap"><div class="row">'
            '<input id="q" class="search" type="search" placeholder="搜尋品名或貨號" aria-label="搜尋品名或貨號">'
            f'{seg}<label class="check"><input id="instock" type="checkbox">隱藏缺貨</label>{fresh_box}'
            '<span id="result" class="result" aria-live="polite"></span></div>'
            f'<nav class="chips" aria-label="商品分類">{chips}</nav></div></div><main class="wrap">']
    for k, c in enumerate(cats):
        cards = [new_card(i) for i in by[c]] + [storenew_card(i) for i in by_s[c]]
        body.append(f'<section class="cat" id="cat-{k}" aria-labelledby="h-{k}" style="--c:var(--c{k % 8})">'
                    f'<h2 id="h-{k}">{e(cat_label(c))} <small>{len(cards)} 項</small></h2>'
                    f'<div class="grid">{"".join(cards)}</div></section>')
    body.append('<p id="none" class="empty" hidden>沒有符合的商品，換個關鍵字試試。</p></main>')
    sn_link = f'・<a href="data/storenew-{sn["checked_at"][:10]}.json">賣場新品資料</a>' if store else ''
    body.append(f'<footer class="wrap"><p>官網新品清單共 {nd["listing_item_count"]} 項。'
                f'<a href="data/new-{today}.json">官網新品資料</a>{sn_link}・<a href="index.html">回本週優惠</a></p></footer>')
    tail = open(os.path.join(TPL, "tail.html"), encoding="utf-8").read().replace("</body>", FILTER_JS + "\n</body>", 1)
    return head + "".join(body) + tail


UQ_TYPES = ["外套／背心", "上衣", "褲裝／裙裝", "洋裝／連身", "內衣／家居服", "配件", "其他服飾"]
UQ_GENDERS = ["女裝", "男裝", "童裝", "嬰幼兒"]


def uq_live(ud, today):
    return [i for i in ud["items"] if not (i.get("ends_on") and i["ends_on"] < today)]


def uq_card(it):
    limited = it["offer_type"] == "期間限定"
    rng = short_range(it.get("starts_on"), it.get("ends_on"))
    when = (when_row("期間限定", rng, it.get("ends_on")) if limited and rng
            else when_row("特價商品", "售完為止", soft=True))
    sale = money(it["sale_price"]) + ("<small> 起</small>" if it.get("sale_price_max") else "")
    price = (f'<div class="tag"><span class="was num">{money(it["base_price"])}</span>'
             f'<span class="less num">−{int(it["discount"]):,}</span><span class="now num">{sale}</span></div>')
    attrs = [e(" / ".join(it["genders"]))]
    if it.get("sizes"):
        attrs.append(f'尺碼 {e(it["sizes"])}')
    if it.get("colors"):
        attrs.append(f'{it["colors"]} 色')
    if it.get("rating") and it.get("review_count"):
        attrs.append(f'<i class="star">★</i> {it["rating"]:.1f}（{it["review_count"]}）')
    img = e(it["image"]) if it.get("image") else ""
    return (
        f'<article class="card uq{" limited" if limited else ""}" id="u-{e(it["product_code"])}" data-ch="{e(" ".join(it["genders"]))}" '
        f'data-limited="{1 if limited else 0}" data-stock="na" data-q="{search_text(it["product_name"], it["item_no"], *it["genders"], it["cloth_type"])}">'
        f'<div class="pic"><img src="{img}" data-full="{img}" loading="lazy" alt="{e(it["product_name"])}">'
        f'<span class="ch">{e(it["offer_type"])}</span><span class="off">省 {money(it["discount"])}</span>'
        f'{zhe(it["base_price"], it["sale_price"])}</div>'
        f'<div class="body"><h3 class="name">{e(it["product_name"])}</h3><span class="sku">#{e(it["item_no"])}</span>'
        f'{price}{when}<p class="attrs">{"".join(f"<span>{x}</span>" for x in attrs)}</p>'
        f'<div class="foot"><span class="pill na">官網價格</span>'
        f'<a href="{e(it["source_url"])}" {EXT}>官網看商品 ↗</a></div></div></article>')


def uq_banner(ud):
    live = uq_live(ud, TODAY[0] or ud["checked_at"][:10])
    lim = [i for i in live if i["offer_type"] == "期間限定"]
    ends = sorted({i["ends_on"] for i in lim if i.get("ends_on")})
    sub = (f'期間限定 {len(lim)} 項' + (f'（至 {md(ends[0])}' + (f'–{md(ends[-1])}' if len(ends) > 1 else '') + '）' if ends else '')
           + f'・特價商品 {len(live) - len(lim)} 項・依女裝／男裝／童裝與衣服類型分類')
    return ('<a class="bf-banner uq-banner" href="uniqlo.html"><span class="bf-tag">UNIQLO</span>'
            f'<b>UNIQLO 優惠 <span class="num">{len(live)}</span> 項</b>'
            f'<span>{sub}</span><i>看服飾 →</i></a>')


def build_uniqlo(ud, today):
    live = uq_live(ud, today)
    cats = [c for c in UQ_TYPES if any(i["cloth_type"] == c for i in live)]
    by = {c: sorted((i for i in live if i["cloth_type"] == c),
                    key=lambda i: (i["offer_type"] != "期間限定", -(i["discount"] / i["base_price"]))) for c in cats}
    lim = [i for i in live if i["offer_type"] == "期間限定"]
    checked = dtfmt(ud["checked_at"])
    head = page_head("UNIQLO 優惠整理｜期間限定與特價",
                     f"UNIQLO 台灣官網期間限定 {len(lim)} 項與特價商品 {len(live) - len(lim)} 項，依女裝、男裝、童裝與衣服類型分類，{checked} 查核。")
    windows = {}
    for i in lim:
        windows.setdefault((i.get("starts_on"), i.get("ends_on")), []).append(i)
    promo = "".join(
        f'<div class="promo"><p class="when">{e(short_range(a, b) or "期間見官網")}</p>'
        f'<h3>期間限定 {len(v)} 項</h3><p>{e("、".join(sorted({x["cloth_type"] for x in v}, key=UQ_TYPES.index)))}</p></div>'
        for (a, b), v in sorted(windows.items(), key=lambda kv: (kv[0][1] or "", kv[0][0] or "")))
    n_g = {g: sum(1 for i in live if g in i["genders"]) for g in UQ_GENDERS}
    stats = (f'<div class="stat store"><b>{len(lim)}</b><span>項期間限定</span></div>'
             f'<div class="stat online"><b>{len(live) - len(lim)}</b><span>項特價商品</span></div>'
             + "".join(f'<div class="stat"><b>{n}</b><span>項{g}</span></div>' for g, n in n_g.items() if n))
    picks = sorted(live, key=lambda i: i["sale_price"] / i["base_price"])[:10]
    top_html = "".join(
        f'<a class="hot" href="#u-{e(i["product_code"])}"><img src="{e(i["image"] or "")}" alt="" loading="lazy">'
        f'<span class="hot-zhe num">{int(i["sale_price"] / i["base_price"] * 100 + 0.5)}<small>折</small></span>'
        f'<span class="hot-name">{e(i["product_name"])}</span>'
        f'<span class="hot-price num">{money(i["sale_price"])}<small>{e(i["genders"][0])}</small></span></a>' for i in picks)
    notes = (f'<p>資料來源：UNIQLO 台灣官網「期間限定」與「特價商品」專區（女裝、男裝、童裝、嬰幼兒），{checked} 查核。'
             '價格為官網售價，實體店舖可能不同；尺碼、顏色庫存以官網為準。</p>'
             '<p>期間限定有官網公告的起訖日，過期自動移除；特價商品是官網降價，沒有固定截止日，售完為止。'
             '同一件商品同時出現在多個專區時合併成一張卡片（例如男女同款）。衣服類型依品名判斷。</p>')
    seg = ('<div class="seg gender" id="seg-ch" role="group" aria-label="性別">'
           '<button type="button" data-ch="all" aria-pressed="true">全部</button>'
           + "".join(f'<button type="button" data-ch="{g}" aria-pressed="false">{g}</button>' for g in UQ_GENDERS if n_g[g])
           + '</div><label class="check"><input id="limited" type="checkbox">只看期間限定</label>')
    chips = "".join(f'<a href="#cat-{k}" style="--c:var(--c{k % 8})"><i></i>{e(c)} <b>{len(by[c])}</b></a>' for k, c in enumerate(cats))
    body = ['<body class="uqpage">' + sitenav("uniqlo.html") + '<header class="hero"><div class="wrap hero-in">'
            '<div class="hero-text"><p class="eyebrow">UNIQLO 台灣・期間限定＆特價</p>'
            f'<h1>UNIQLO 優惠<span class="period num">{ymd(ud["checked_at"][:10])} 查核</span></h1>'
            f'<p class="updated">官網查核 {checked}・價格以官網為準</p></div>'
            f'<div class="burst" aria-label="共 {len(live)} 項"><span class="num">{len(live)}</span>項優惠</div></div></header>'
            f'<div class="wrap intro"><div class="stats">{stats}</div>'
            + (f'<h2 class="strip-title">期間限定檔期</h2><div class="promos">{promo}</div>' if promo else '')
            + f'<h2 class="strip-title">折扣最多</h2><div class="hots" tabindex="0" aria-label="折數最低的商品">{top_html}</div>'
            f'<details class="notes"><summary>資料來源與說明</summary>{notes}</details></div>'
            '<div class="toolbar"><div class="wrap"><div class="row">'
            '<input id="q" class="search" type="search" placeholder="搜尋品名，例如 HEATTECH、牛仔褲" aria-label="搜尋品名">'
            f'{seg}<span id="result" class="result" aria-live="polite"></span></div>'
            f'<nav class="chips" aria-label="衣服分類">{chips}</nav></div></div><main class="wrap">']
    for k, c in enumerate(cats):
        cards = [uq_card(i) for i in by[c]]
        body.append(f'<section class="cat" id="cat-{k}" aria-labelledby="h-{k}" style="--c:var(--c{k % 8})">'
                    f'<h2 id="h-{k}">{e(c)} <small>{len(cards)} 項</small></h2>'
                    f'<div class="grid">{"".join(cards)}</div></section>')
    body.append('<p id="none" class="empty" hidden>沒有符合的商品，換個關鍵字或切回「全部」。</p></main>')
    body.append(f'<footer class="wrap"><p>UNIQLO 資料為官網公開價格整理，非官方網站。'
                f'<a href="data/uniqlo-{ud["checked_at"][:10]}.json">查核資料</a>・<a href="index.html">回 Costco 本週優惠</a></p></footer>')
    tail = open(os.path.join(TPL, "tail.html"), encoding="utf-8").read().replace("</body>", FILTER_JS + "\n</body>", 1)
    return head + "".join(body) + tail


def inherit_ends(days):
    """還沒人工核對的目擊沒有截止日時，沿用同貨號上一次目擊的價牌截止日（規則與 check_site 一致）。
    days 依目擊日排序處理，直接改 items；只沿用照片上讀到的日期，不推定。"""
    latest = {}
    for day in sorted(days, key=lambda x: x["observed_on"]):
        items = []
        for x in day["items"]:
            prev, prev_day = latest.get(x["item_no"], (None, None))
            if (prev and not x.get("ends_on") and prev.get("ends_on") and day.get("human_verified") is False
                    and not x.get("human_verified")):
                x = dict(x, ends_on=prev["ends_on"],
                         date_note=f"截止日沿用 {md(prev_day)} 目擊時人工核對的價牌；本次照片尚未核對。")
            else:  # 沿用的截止日仍記成原本那次目擊讀到的
                prev_day = day["observed_on"]
            latest[x["item_no"]] = (x, prev_day)
            items.append(x)
        day["items"] = items


def load_data(path):
    """讀資料檔並在建站時修正分類（人工指定、仍為「其他」者再判斷一次）。"""
    d = json.load(open(path, encoding="utf-8"))
    for it in d.get("items") or []:
        it["category"] = refine(it)
    return d


def build(weekly_path, daybuy_paths, today, site):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from grouping import group_items

    w = load_data(weekly_path)
    # 本週所有賣場目擊合併；同貨號以最新目擊為準，截止日已過的不列
    if isinstance(daybuy_paths, str):
        daybuy_paths = [daybuy_paths]
    all_days = [(load_data(p), p) for p in (daybuy_paths or [])]
    # 跟 check_site 一樣看最近 12 篇目擊，沿用先前人工核對讀到的截止日
    history = [load_data(p) for p in sorted(glob.glob(os.path.join(ROOT, "data", "daybuy-*.json")))[-12:]
               if p not in (daybuy_paths or [])]
    inherit_ends(history + [x for x, _ in all_days])
    # 黑五等活動目擊另外放到專頁，首頁只放一般賣場目擊
    bf = [x for x, _ in all_days if x.get("event")]
    pairs = [(x, p) for x, p in all_days if not x.get("event")]
    daybuy_paths = [p for _, p in pairs]
    days = [x for x, _ in pairs]
    days.sort(key=lambda x: x["observed_on"])
    d = days[-1] if days else None
    daybuy_path = daybuy_paths[-1] if daybuy_paths else None
    merged = {}
    for day in days:
        for i in day["items"]:
            merged[i["item_no"]] = i
    off = [i for i in w["items"] if not expired(i, today)] if fresh_enough(w["checked_at"], today) else []
    wh = [i for i in sorted(merged.values(), key=lambda i: i["observed_on"], reverse=True) if not expired(i, today)]
    n_raw = len(merged)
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
    obs_days = sorted({i["observed_on"] for i in wh})
    obs = (md(obs_days[0]) if len(obs_days) == 1 else f"{md(obs_days[0])}–{md(obs_days[-1])}") if obs_days else (md(d["observed_on"]) if d else None)
    checked = dtfmt(w["checked_at"])
    n_out = sum(1 for i in off if i.get("stock_status") == "outOfStock")
    n_low = sum(1 for i in off if i.get("stock_status") == "lowStock")

    desc = (f"Costco 台灣 {period} 官方線上優惠與官網活動；" +
            (f"另含{obs}現場目擊價牌，現場與線上價分開標示。" if wh else "") + "提供價格、庫存與高清圖片。")
    head = page_head(f"Costco 本週優惠｜{ws[:4]}/{period}", desc)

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
             '線上價不代表賣場價。沒有標明起迄日的商品不推定整週有效。</p>',
             f'<p>本站只採用最近 {MAX_AGE_DAYS} 天內看到或查核的資料（{ymd(cutoff(today))} 以後），更早的目擊即使來源網站還在也不列出。</p>']
    if d and wh:
        dropped = n_raw - len(wh)
        links = "、".join(f'<a href="{e(x["source_url"])}" {EXT}>{md(x["observed_on"])}</a>' for x in days)
        notes.append(f'<p>賣場目擊：來自今購百科文章（{links}，<b>非官方整理</b>），同一貨號以最新一天的目擊為準，'
                     '價格與截止日以價牌照片為準，點圖可放大。目擊不保證目前仍有效或有庫存。'
                     + (f'已移除 {dropped} 項價牌截止日已過的項目。' if dropped else '') + '</p>')
    elif d:
        notes.append(f'<p>{obs} 賣場目擊項目皆已過價牌截止日，本期不列出；請看<a href="{e(d["source_url"])}" {EXT}>今購原文</a>。</p>')
    notes.append('<p>同型號只差尺寸、度數、坪數或顏色的商品合併成一張卡片，展開可看每個規格的價格與庫存。</p>')
    for extra in site.get("extra_notes", []):
        notes.append(f"<p>{extra}</p>")

    # 本週下殺：折數最低的 10 項（線上＋賣場）
    picks = []
    for i in off:
        picks.append((i["sale_price"] / i["base_price"], i, "線上"))
    for i in wh:
        if i.get("sale_price") is not None and i.get("caption_base_price"):
            picks.append((i["sale_price"] / i["caption_base_price"], i, "賣場"))
    picks.sort(key=lambda x: x[0])
    seen, top = set(), []
    for r, i, ch in picks:
        key = re.sub(r"\s*\d.*$", "", i["product_name"])[:10]
        if key in seen:
            continue
        seen.add(key)
        top.append((r, i, ch))
        if len(top) == 10:
            break
    top_html = "".join(
        f'<a class="hot" href="#i-{e(i["item_no"])}"><img src="{e(i["thumbnail"])}" alt="" loading="lazy">'
        f'<span class="hot-zhe num">{int(r * 100 + 0.5)}<small>折</small></span>'
        f'<span class="hot-name">{e(i["product_name"])}</span>'
        f'<span class="hot-price num">{money(i["sale_price"])}<small>{ch}</small></span></a>' for r, i, ch in top)

    total = len(off) + len(wh)
    body = ['<body>' + sitenav("index.html") + '<header class="hero"><div class="wrap hero-in">'
            '<div class="hero-text"><p class="eyebrow">COSTCO 台灣・每週優惠整理</p>'
            f'<h1>本週優惠<br><span class="period num">{ws[:4]}/{period}</span></h1>'
            f'<p class="updated">官網查核 {checked}' + (f'・賣場目擊 {ymd(d["observed_on"])}' if wh else '') + '</p></div>'
            f'<div class="burst" aria-label="本週共 {total} 項"><span class="num">{total}</span>項優惠</div>'
            '</div></header>'
            f'<div class="wrap intro"><div class="stats">{stat_html}</div>'
            + (f'<h2 class="strip-title">本週下殺</h2><div class="hots" tabindex="0" aria-label="折數最低的商品">{top_html}</div>' if top else '')
            + (bf_banner(bf, today) if bf else '')
            + (new_banner(site["_new"], site.get("_storenew")) if site.get("_new") else '')
            + (uq_banner(site["_uniqlo"]) if site.get("_uniqlo") else '')
            + (f'<h2 class="strip-title">官網活動</h2>{promo_html}' if promo_html else '')
            + f'<details class="notes"><summary>資料來源與說明</summary>{"".join(notes)}</details></div>']

    chips = "".join(f'<a href="#cat-{k}" style="--c:var(--c{k % 8})"><i></i>{e(cat_label(c))} <b>{len(by[c][0]) + len(by[c][1])}</b></a>' for k, c in enumerate(cats))
    body.append(
        '<div class="toolbar"><div class="wrap"><div class="row">'
        '<input id="q" class="search" type="search" placeholder="搜尋品名或貨號，例如 冷氣、#123456" aria-label="搜尋品名或貨號">'
        '<div class="seg" id="seg-ch" role="group" aria-label="來源">'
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
        body.append(f'<section class="cat" id="cat-{k}" aria-labelledby="h-{k}" style="--c:var(--c{k % 8})">'
                    f'<h2 id="h-{k}">{e(cat_label(c))} <small>{len(cards)} 項</small></h2>'
                    f'<div class="grid">{"".join(cards)}</div></section>')
    body.append('<p id="none" class="empty" hidden>沒有符合的商品，換個關鍵字或切回「全部」。</p></main>')

    foot = (f'<p>本次核對官方優惠專區 {w.get("listing_item_count", len(w["items"]) + len(w.get("skipped", [])))} 個貨號，'
            f'收錄 {len(off)} 筆；{len(w.get("skipped", []))} 筆因需登入、多規格母商品或價格折扣不一致而略過，未收錄不代表沒有優惠。'
            f'<a href="{os.path.relpath(weekly_path, ROOT)}">查核資料與略過原因</a>'
            + (f'・<a href="{os.path.relpath(daybuy_path, ROOT)}">賣場圖片與來源紀錄</a>' if d and wh else "") + '</p>')
    arch = " · ".join(f'<a href="{e(a["href"])}">{e(a["label"])}</a>' for a in site.get("archives", [])
                      if os.path.exists(os.path.join(ROOT, a["href"])))
    if arch:
        foot += f'<p>歷史紀錄（過去期數，非目前優惠）：{arch}</p>'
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
    w0 = load_data(weekly)
    if a.daybuy:
        daybuy = a.daybuy.split(",")
    else:
        daybuy = []
        for f in sorted(glob.glob(os.path.join(ROOT, "data", "daybuy-*.json"))):
            if re.search(r"-\d{4}-\d{2}-\d{2}\.json$", f) and not fresh_enough(os.path.basename(f)[7:17], a.today):
                continue  # 超過兩週的目擊不採用
            if not re.search(r"-\d{4}-\d{2}-\d{2}\.json$", f):
                continue
            if os.path.basename(f)[7:17] >= w0["week_start"]:
                daybuy.append(f)
            elif load_data(f).get("event"):
                daybuy.append(f)  # 跨週的活動目擊（黑五）
        regular = [f for f in daybuy if not load_data(f).get("event")]
        if not regular and latest("daybuy-*.json") and fresh_enough(os.path.basename(latest("daybuy-*.json"))[7:17], a.today):
            daybuy.append(latest("daybuy-*.json"))  # 本週還沒有目擊文章時，沿用最新一篇（黑五檔不算）
    TODAY[0] = a.today
    site = json.load(open(os.path.join(ROOT, "data", "site.json"), encoding="utf-8"))
    uq_file = latest("uniqlo-*.json")
    if uq_file and fresh_enough(os.path.basename(uq_file)[7:17], a.today):
        site["_uniqlo"] = json.load(open(uq_file, encoding="utf-8"))
        if uq_live(site["_uniqlo"], a.today):
            PAGES.add("uniqlo.html")
        else:
            site["_uniqlo"] = None
    bf_check = [load_data(f) for f in daybuy]
    bf_check = [x for x in bf_check if x.get("event")]
    if bf_check and merge_bf(bf_check, a.today)[0]:
        PAGES.add("black-friday.html")
    new_file = latest("new-*.json")
    if new_file and not fresh_enough(os.path.basename(new_file)[4:14], a.today):
        new_file = None  # 官網新品資料超過兩週就不放
    if new_file:
        PAGES.add("new.html")
        site["_new"] = load_data(new_file)
        site["_new"]["items"] = [i for i in site["_new"]["items"] if not expired(i, a.today)]  # 新品特價已截止的不放
        sn_file = latest("storenew-*.json")
        site["_storenew"] = load_data(sn_file) if sn_file else None
        if site["_storenew"]:
            sn = site["_storenew"]
            sn["items"] = [i for i in sn["items"] if fresh_enough(i.get("sighted_on"), a.today)]
            sn["since"] = max(sn.get("since", ""), cutoff(a.today))
        nout = os.path.join(os.path.dirname(a.out), "new.html")
        open(nout, "w", encoding="utf-8").write(build_new(site["_new"], site, site["_storenew"], a.today))
        print(f"wrote {nout}", file=sys.stderr)
    if site.get("_uniqlo"):
        uout = os.path.join(os.path.dirname(a.out), "uniqlo.html")
        open(uout, "w", encoding="utf-8").write(build_uniqlo(site["_uniqlo"], a.today))
        print(f"wrote {uout}", file=sys.stderr)
    out = build(weekly, daybuy, a.today, site)
    open(a.out, "w", encoding="utf-8").write(out)
    bf_days = [load_data(f) for f in daybuy]
    bf_days = [x for x in bf_days if x.get("event")]
    if bf_days and merge_bf(bf_days, a.today)[0]:
        bf_out = os.path.join(os.path.dirname(a.out), "black-friday.html")
        open(bf_out, "w", encoding="utf-8").write(build_bf(bf_days, a.today, site, load_data(weekly)))
        print(f"wrote {bf_out}", file=sys.stderr)
    else:
        bf_out = os.path.join(os.path.dirname(a.out), "black-friday.html")
        if os.path.exists(bf_out):  # 活動已結束：舊頁沒有連結又含過期品項，移除
            os.remove(bf_out)
            print(f"removed {bf_out}（黑色購物節已無有效資料）", file=sys.stderr)
    print(f"wrote {a.out} from {os.path.relpath(weekly, ROOT)} + {[os.path.relpath(x, ROOT) for x in daybuy]}", file=sys.stderr)


if __name__ == "__main__":
    main()
