#!/usr/bin/env python3
"""每週更新流程：封存目前首頁 → 抓官網 → 抓今購 → 重建 index.html → 檢查。

用法：python3 tools/update_all.py [--skip-daybuy] [--work DIR]
排程（.github/workflows/weekly-update.yml）每週一呼叫這支，再把結果開成 PR，等 Yan 合併才上線。
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = dt.timezone(dt.timedelta(hours=8))


def run(*cmd):
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT).returncode


def md(s):
    d = dt.date.fromisoformat(s)
    return f"{d.month}/{d.day}"


def dated(pattern):
    return sorted(f for f in glob.glob(os.path.join(ROOT, "data", pattern)) if re.search(r"-\d{4}-\d{2}-\d{2}\.json$", f))


def archive_current():
    """把目前 index.html 存成 archive-<上期查核日>.html，並加到 site.json 歷史紀錄最前面。"""
    w = json.load(open(dated("weekly-*.json")[-1], encoding="utf-8"))
    days = dated("daybuy-*.json")
    d = json.load(open(days[-1], encoding="utf-8")) if days else None
    html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    n = len(re.findall(r'<(?:div|article) class="card[ "]', html)) + len(re.findall(r'<tr id="i-', html)) - len(re.findall(r'class="card online group', html))
    name = f"archive-{w['checked_on']}.html"
    site_path = os.path.join(ROOT, "data", "site.json")
    site = json.load(open(site_path, encoding="utf-8"))
    if any(a["href"] == name for a in site["archives"]):
        print(f"{name} 已封存，略過")
        return
    shutil.copyfile(os.path.join(ROOT, "index.html"), os.path.join(ROOT, name))
    has_store = 'data-ch="store"' in html.replace('data-ch="store" aria-pressed', '')
    label = (f"{md(w['checked_on'])} 線上優惠與 {md(d['observed_on'])} 賣場目擊（{n} 則）" if d and has_store
             else f"{md(w['checked_on'])} 首頁快照（{n} 筆線上優惠）")
    site["archives"].insert(0, {"href": name, "label": label})
    with open(site_path, "w", encoding="utf-8") as f:
        json.dump(site, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"封存 {name}：{label}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-daybuy", action="store_true")
    ap.add_argument("--work", default=os.path.join(ROOT, ".work"))
    a = ap.parse_args()
    archive_current()
    if run(sys.executable, "tools/scrape_costco.py"):
        sys.exit("官網抓取失敗")
    if run(sys.executable, "tools/scrape_new.py"):
        print("新品抓取失敗，沿用上一期新品資料", file=sys.stderr)
    if run(sys.executable, "tools/scrape_daybuy_new.py", "--days", "14"):
        print("今購賣場新品抓取失敗，沿用上一期資料", file=sys.stderr)
    if not a.skip_daybuy and run(sys.executable, "tools/scrape_daybuy.py", "--work", a.work):
        print("今購抓取失敗，沿用上一期賣場資料", file=sys.stderr)
    w = dated("weekly-*.json")[-1]
    days = dated("daybuy-*.json")
    wd = json.load(open(w, encoding="utf-8"))
    if days:
        wd["warehouse_data_file"] = os.path.relpath(days[-1], ROOT)
        wd["warehouse_update_status"] = "processed"
        with open(w, "w", encoding="utf-8") as f:
            json.dump(wd, f, ensure_ascii=False, indent=2)
            f.write("\n")
    if run(sys.executable, "tools/build_site.py"):
        sys.exit("產生網站失敗")
    if run(sys.executable, "tools/prune_images.py"):
        print("清除過期圖片失敗，略過", file=sys.stderr)
    sys.exit(run(sys.executable, "tools/check_site.py"))


if __name__ == "__main__":
    main()
