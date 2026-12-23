#!/usr/bin/env python3
"""每週更新流程：抓官網 → 抓今購 → 換週時封存舊首頁 → 重建 index.html → 清圖 → 檢查。

用法：python3 tools/update_all.py [--skip-daybuy] [--work DIR]
排程（.github/workflows/weekly-update.yml）每週一、週六中午呼叫這支，再把結果開成 PR，等 Yan 合併才上線。
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-daybuy", action="store_true")
    ap.add_argument("--work", default=os.path.join(ROOT, ".work"))
    a = ap.parse_args()
    if run(sys.executable, "tools/scrape_costco.py"):
        sys.exit("官網抓取失敗")
    if run(sys.executable, "tools/scrape_new.py"):
        print("新品抓取失敗，沿用上一期新品資料", file=sys.stderr)
    if run(sys.executable, "tools/scrape_daybuy_new.py", "--days", "14"):
        print("今購賣場新品抓取失敗，沿用上一期資料", file=sys.stderr)
    if run(sys.executable, "tools/scrape_uniqlo.py"):
        print("UNIQLO 抓取失敗，沿用上一期資料", file=sys.stderr)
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
    if run(sys.executable, "tools/archive.py"):
        sys.exit("封存舊首頁失敗")
    if run(sys.executable, "tools/build_site.py"):
        sys.exit("產生網站失敗")
    if run(sys.executable, "tools/prune_images.py"):
        print("清除過期圖片失敗，略過", file=sys.stderr)
    sys.exit(run(sys.executable, "tools/check_site.py"))


if __name__ == "__main__":
    main()
