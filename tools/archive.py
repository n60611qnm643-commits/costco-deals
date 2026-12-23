#!/usr/bin/env python3
"""換週時把目前的 index.html 封存成 archive-<週起日>.html，並加進頁尾「歷史紀錄」。

用法：
  python3 tools/archive.py            # 抓完新一期官網資料、重建頁面之前執行（update_all 會自動呼叫）
  python3 tools/archive.py --dry-run  # 只顯示會做什麼

規則：
- 目前頁面的週起日（頁尾連到的 data/weekly-<日期>.json）跟最新一期官網資料相同 → 同一週，不封存。
  週一、週六都會更新，所以封存下來的是那一週最後的版本。
- 封存頁頁首加上「歷史封存，非目前優惠」並連回本週優惠；加 noindex。
- 拿掉「為你推薦」（不拿舊商品推薦）與「剩 N 天」倒數（建站當下算的，事後會誤導）。
- 封存頁的圖片照樣在 14 天後由 prune_images.py 清掉，只留文字紀錄。
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEEK_RE = re.compile(r'href="data/weekly-(\d{4}-\d{2}-\d{2})\.json"')
RECO_MARK = "dealsnote.prefs.v1"  # tools/templates/reco.js 裡才有的字串


def md(s):
    d = dt.date.fromisoformat(s)
    return f"{d.month}/{d.day}"


def page_week(html):
    """頁面目前顯示的是哪一週（頁尾連到的官網資料檔）。"""
    m = WEEK_RE.search(html)
    return m.group(1) if m else None


def latest_week(root=ROOT):
    files = sorted(f for f in glob.glob(os.path.join(root, "data", "weekly-*.json"))
                   if re.search(r"weekly-\d{4}-\d{2}-\d{2}\.json$", f))
    return os.path.basename(files[-1])[7:17] if files else None


def week_end(ws, root=ROOT):
    p = os.path.join(root, "data", f"weekly-{ws}.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            we = json.load(f).get("week_end")
        if we:
            return we
    return (dt.date.fromisoformat(ws) + dt.timedelta(days=6)).isoformat()


def count_items(html):
    return len(re.findall(r'<article class="card[ "]', html))


def to_archive(html, ws, we):
    """把本期頁面改成封存頁。"""
    period = f"{md(ws)}–{md(we)}"
    banner = ('<div class="archive-banner" role="note" style="background:#fff4d6;color:#5b4300;border-bottom:1px solid #e9d28c;'
              'padding:12px 16px;text-align:center;font-weight:700;line-height:1.6">'
              f'歷史封存：這是 {period} 那一週的頁面，<u>不是目前的優惠</u>，價格與庫存可能已經改變。'
              ' <a href="index.html" style="color:inherit">看本週優惠 →</a></div>')
    out = html
    out = out.replace("<head>", '<head><meta name="robots" content="noindex">', 1)
    out = re.sub(r"<title>([^<]*)</title>", lambda m: f"<title>【封存 {period}】{m.group(1)}</title>", out, count=1)
    out = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + banner, out, count=1)
    # 拿掉「為你推薦」整段程式
    out = re.sub(r"<script>(?:(?!</script>).)*?" + re.escape(RECO_MARK) + r".*?</script>", "", out, flags=re.S)
    # 拿掉倒數與紅色提醒
    out = re.sub(r"・(?:剩 \d+ 天|今天截止)", "", out)
    out = out.replace('class="when-row urgent"', 'class="when-row"')
    return out


def archive(root=ROOT, dry_run=False, log=print):
    """回傳封存檔名；不需要封存時回傳 None。"""
    index = os.path.join(root, "index.html")
    if not os.path.exists(index):
        log("沒有 index.html，略過封存")
        return None
    with open(index, encoding="utf-8") as f:
        html = f.read()
    ws, new_ws = page_week(html), latest_week(root)
    if not ws:
        log("目前頁面找不到週起日（頁尾沒有 data/weekly-*.json 連結），略過封存")
        return None
    if ws == new_ws:
        log(f"目前頁面就是最新一期（{ws}），同一週不封存")
        return None
    name = f"archive-{ws}.html"
    if os.path.exists(os.path.join(root, name)):
        log(f"{name} 已存在，略過")
        return None
    we = week_end(ws, root)
    label = f"{md(ws)}–{md(we)}（{count_items(html)} 筆）"
    if dry_run:
        log(f"會封存 {name}：{label}")
        return name
    with open(os.path.join(root, name), "w", encoding="utf-8") as f:
        f.write(to_archive(html, ws, we))
    site_path = os.path.join(root, "data", "site.json")
    site = {}
    if os.path.exists(site_path):
        with open(site_path, encoding="utf-8") as f:
            site = json.load(f)
    arch = [a for a in site.get("archives", []) if a.get("href") != name]
    arch.insert(0, {"href": name, "label": label, "week_start": ws, "week_end": we})
    site["archives"] = sorted(arch, key=lambda a: a.get("week_start") or a["href"], reverse=True)
    with open(site_path, "w", encoding="utf-8") as f:
        json.dump(site, f, ensure_ascii=False, indent=2)
        f.write("\n")
    log(f"封存 {name}：{label}")
    return name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    archive(dry_run=a.dry_run, log=lambda s: print(s, file=sys.stderr))


if __name__ == "__main__":
    main()
