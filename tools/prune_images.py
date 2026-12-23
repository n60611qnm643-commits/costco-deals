#!/usr/bin/env python3
"""刪掉過期圖片，控制網站大小。

保留：目前頁面（index / black-friday / new）用到的圖，以及最近 14 天內資料可能用到的圖
（兩週內的官網優惠、官網新品、今購目擊與賣場新品；價牌截止日已過的目擊不算）。
刪除：其餘 images/ 底下的圖片。
封存頁（archive-*.html）裡指向已刪圖片的 <img> 換成「圖片已過期移除」文字、指向已刪資料檔的連結改成純文字，文字紀錄保留。

用法：python3 tools/prune_images.py [--dry-run] [--today YYYY-MM-DD]
注意：刪除只影響目前版本與 GitHub Pages 發布大小；git 歷史仍保留舊檔。
"""
import argparse
import datetime as dt
import glob
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = dt.timezone(dt.timedelta(hours=8))
MAX_AGE_DAYS = 14
PAGES = ("index.html", "black-friday.html", "new.html", "uniqlo.html")
IMG_RE = re.compile(r'(?:src|data-full|href)="(images/[^"]+)"')


def refs(item):
    out = {item.get(k) for k in ("image", "thumbnail")}
    out |= {x.get(k) for x in item.get("extra_images") or [] for k in ("image", "thumbnail")}
    return {r for r in out if r}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--today", default=dt.datetime.now(TZ).date().isoformat())
    a = ap.parse_args()
    cut = (dt.date.fromisoformat(a.today) - dt.timedelta(days=MAX_AGE_DAYS)).isoformat()

    keep = set()
    for p in PAGES:
        if os.path.exists(os.path.join(ROOT, p)):
            keep |= set(IMG_RE.findall(open(os.path.join(ROOT, p), encoding="utf-8").read()))
    for f in glob.glob(os.path.join(ROOT, "data", "*.json")):
        name = os.path.basename(f)
        m = re.search(r"(\d{4}-\d{2}-\d{2})\.json$", name)
        if not m:
            continue
        d = json.load(open(f, encoding="utf-8"))
        if name.startswith("storenew-"):
            for i in d["items"]:
                if (i.get("sighted_on") or "") >= cut:
                    keep |= refs(i)
            continue
        date = d.get("observed_on") or (d.get("checked_at") or m.group(1))[:10]
        if date < cut:
            continue
        for i in d.get("items", []):
            if i.get("ends_on") and i["ends_on"] < a.today:
                continue  # 價牌截止日已過，不會再顯示
            keep |= refs(i)

    every = [os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "images", "**", "*.*"), recursive=True)]
    drop = sorted(p for p in every if p not in keep)
    size = sum(os.path.getsize(os.path.join(ROOT, p)) for p in drop)
    kept = sum(os.path.getsize(os.path.join(ROOT, p)) for p in every if p in keep)
    print(f"cutoff {cut}: keep {len(every) - len(drop)} images ({kept / 1e6:.0f} MB), "
          f"delete {len(drop)} images ({size / 1e6:.0f} MB)")
    if a.dry_run:
        return

    dropset = set(drop)
    for arch in glob.glob(os.path.join(ROOT, "archive-*.html")):
        h = open(arch, encoding="utf-8").read()
        n = 0

        def sub(m):
            nonlocal n
            if set(IMG_RE.findall(m.group(0))) & dropset:
                n += 1
                return ('<div style="width:190px;height:160px;display:flex;align-items:center;justify-content:center;'
                        'background:#f1eee6;color:#646872;border-radius:8px;font-size:13px">圖片已過期移除</div>')
            return m.group(0)
        h2 = re.sub(r"<img\b[^>]*>", sub, h)
        h2 = re.sub(r'<a href="(images/[^"]+)"[^>]*>([^<]*)</a>',
                    lambda m: m.group(2) if m.group(1) in dropset else m.group(0), h2)
        h2 = re.sub(r'<a href="(data/[^"]+)"[^>]*>([^<]*)</a>',  # 資料檔已刪除：連結改成純文字
                    lambda m: m.group(0) if os.path.exists(os.path.join(ROOT, m.group(1))) else m.group(2), h2)
        if h2 != h:
            open(arch, "w", encoding="utf-8").write(h2)
            print(f"  {os.path.basename(arch)}: {n} 張圖改為已移除")
    for p in drop:
        os.remove(os.path.join(ROOT, p))
    for dpath in sorted(glob.glob(os.path.join(ROOT, "images", "**"), recursive=True), reverse=True):
        if os.path.isdir(dpath) and not os.listdir(dpath):
            os.rmdir(dpath)


if __name__ == "__main__":
    main()
