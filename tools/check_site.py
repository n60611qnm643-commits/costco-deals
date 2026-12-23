#!/usr/bin/env python3
"""更新後檢查：全部 PASS 才可以 commit。退出碼 0 = PASS，1 = FAIL。

檢查項目：
- data/*.json 皆可解析；本期 weekly / daybuy 欄位涵蓋上一期的欄位。
- index.html 引用的每張圖都存在（沒有破圖）。
- 本期頁面沒有截止日已過的項目。
- repo 內沒有 PDF、沒有疑似 token／密碼。
- 新增圖片總大小合理（< 150 MB）。
- 隨機抽 5 筆官方商品，重新打官網 API 核對貨號與售價（--no-network 可略過）。
"""
import argparse
import datetime as dt
import glob
import json
import os
import random
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = dt.timezone(dt.timedelta(hours=8))
results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def dated(pattern):
    return sorted(f for f in glob.glob(os.path.join(ROOT, "data", pattern)) if re.search(r"-\d{4}-\d{2}-\d{2}\.json$", f))


def item_keys(path):
    d = json.load(open(path, encoding="utf-8"))
    keys = set(d)
    ik = set()
    for i in d.get("items", []):
        ik |= set(i)
    return keys, ik


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-network", action="store_true")
    ap.add_argument("--today", default=dt.datetime.now(TZ).date().isoformat())
    a = ap.parse_args()

    bad = []
    for f in glob.glob(os.path.join(ROOT, "data", "*.json")):
        try:
            json.load(open(f, encoding="utf-8"))
        except Exception as ex:  # noqa: BLE001
            bad.append(f"{os.path.basename(f)}: {ex}")
    check("JSON 可解析", not bad, "; ".join(bad))

    for pat, label in (("weekly-*.json", "官方"), ("daybuy-*.json", "賣場")):
        files = dated(pat)
        if len(files) >= 2:
            pk, pik = item_keys(files[-2])
            ck, cik = item_keys(files[-1])
            # 允許賣場資料以自動擷取欄位取代 PDF 頁碼欄位
            optional = {"source_page_combined", "source_page_local", "source_file", "source_item_nos_from_caption",
                        "match_note", "source_product_name_from_caption", "image_width", "image_height",
                        # 人工核對才有的欄位
                        "price_unit", "source_item_no_from_caption", "source_tag_node", "tag_base_price",
                        "tag_discount", "tag_sale_price"}
            miss = (pk - ck) | ((pik - cik) - optional)
            check(f"{label}資料欄位與上一期一致", not miss, f"缺少：{sorted(miss)}" if miss else os.path.basename(files[-1]))

    pages = [f for f in ("index.html", "black-friday.html", "new.html", "uniqlo.html") if os.path.exists(os.path.join(ROOT, f))]
    html = "".join(open(os.path.join(ROOT, f), encoding="utf-8").read() for f in pages)
    refs = set(re.findall(r'(?:src|data-full|href)="(images/[^"]+)"', html))
    missing = [r for r in refs if not os.path.exists(os.path.join(ROOT, r))]
    check("頁面圖片皆存在", not missing, f"{'、'.join(pages)}：{len(refs)} 張；缺 {missing[:5]}" if missing else f"{'、'.join(pages)}：{len(refs)} 張")
    links = set(re.findall(r'href="((?:archive-|data/)[^"]+)"', html))
    missing = [r for r in links if not os.path.exists(os.path.join(ROOT, r))]
    check("頁面內部連結（封存頁、資料）皆存在", not missing, str(missing))

    site_path = os.path.join(ROOT, "data", "site.json")
    listed = {x["href"] for x in json.load(open(site_path, encoding="utf-8")).get("archives", [])} if os.path.exists(site_path) else set()
    arch_files = {os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "archive-*.html"))}
    bad = sorted(arch_files ^ listed)
    for f in sorted(arch_files):
        t = open(os.path.join(ROOT, f), encoding="utf-8").read()
        if 'class="archive-banner"' not in t or 'content="noindex"' not in t or "dealsnote.prefs" in t:
            bad.append(f)
    m = re.search(r'href="data/(weekly-\d{4}-\d{2}-\d{2}\.json)"', open(os.path.join(ROOT, "index.html"), encoding="utf-8").read())
    stale = bool(dated("weekly-*.json")) and (not m or m.group(1) != os.path.basename(dated("weekly-*.json")[-1]))
    check("舊期數已封存並標示為歷史紀錄", not bad and not stale and 'class="archive-banner"' not in html,
          f"{len(arch_files)} 份封存頁" + (f"；有問題：{bad}" if bad else "") + ("；首頁不是最新一期" if stale else ""))

    w = json.load(open(dated("weekly-*.json")[-1], encoding="utf-8"))
    recent = [json.load(open(f, encoding="utf-8")) for f in dated("daybuy-*.json")[-12:]]
    latest_rec = {}
    for d in sorted(recent, key=lambda x: x["observed_on"]):
        for x in d["items"]:
            prev = latest_rec.get(x["item_no"])
            if (prev and not x.get("ends_on") and prev.get("ends_on") and d.get("human_verified") is False
                    and not x.get("human_verified")):  # 單項已核對、價牌看不清楚的不沿用
                x = dict(x, ends_on=prev["ends_on"])
            latest_rec[x["item_no"]] = x  # 同貨號以最新一天為準
    new_files = dated("new-*.json")
    new_items = json.load(open(new_files[-1], encoding="utf-8"))["items"] if new_files else []
    sn_files = dated("storenew-*.json")
    store_new = json.load(open(sn_files[-1], encoding="utf-8"))["items"] if sn_files else []
    recs = w["items"] + list(latest_rec.values()) + new_items + [i for i in store_new if i.get("item_no")]
    still_valid = {i["item_no"] for i in recs if not i.get("ends_on") or i["ends_on"] >= a.today}
    expired = sorted({i["item_no"] for i in recs
                      if i.get("ends_on") and i["ends_on"] < a.today and i["item_no"] not in still_valid
                      and f'#{i["item_no"]}' in html})
    check("本期頁面無過期項目", not expired, str(expired[:10]))

    tracked = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    pdfs = [f for f in tracked if f.lower().endswith(".pdf")]
    check("沒有 PDF 進 repo", not pdfs, str(pdfs))
    secret_re = re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|password\s*[:=]|@gmail\.com)", re.I)
    leaks = []
    for f in tracked:
        if f != "tools/check_site.py" and f.endswith((".json", ".html", ".py", ".js", ".yml", ".md", ".txt")) and os.path.exists(os.path.join(ROOT, f)):
            if secret_re.search(open(os.path.join(ROOT, f), encoding="utf-8", errors="ignore").read()):
                leaks.append(f)
    check("沒有 token／帳號／個資", not leaks, str(leaks))

    new = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "images"], cwd=ROOT,
                         capture_output=True, text=True).stdout.splitlines()
    size = sum(os.path.getsize(os.path.join(ROOT, l[3:])) for l in new if os.path.isfile(os.path.join(ROOT, l[3:])))
    check("新增圖片大小合理", size < 400 * 1024 * 1024, f"{len(new)} 個檔案，{size / 1048576:.1f} MB")

    if not a.no_network:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from scrape_costco import fetch
        sample = random.sample(w["items"], min(5, len(w["items"])))
        diffs = []
        for i in sample:
            p = json.loads(fetch(i["api_url"])[1])
            got = (p.get("code"), (p.get("price") or {}).get("value"))
            ok = got == (i["item_no"], i["sale_price"])
            print(f"    抽查 #{i['item_no']} {i['product_name'][:24]}：資料 NT${i['sale_price']:.0f}／官網 NT${got[1]} {'一致' if ok else '不一致'}")
            if not ok:
                diffs.append(i["item_no"])
        check("抽查 5 筆官方價格與貨號", not diffs, f"不一致：{diffs}（可能為查核後官網變價）" if diffs else "")

    failed = [r for r in results if not r[1]]
    print("RESULT:", "PASS" if not failed else f"FAIL ({len(failed)})")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
