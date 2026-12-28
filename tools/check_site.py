#!/usr/bin/env python3
"""更新後檢查：RESULT 是 PASS 才可以 commit。

用法：python3 tools/check_site.py [--no-network] [--today YYYY-MM-DD]

每一項的結果分四種，不混在一起：
  PASS     通過
  FAIL     有問題，要修
  UNKNOWN  程式沒辦法判斷，要人看（例如價牌照片上的數字、尚未人工核對的資料）
  BLOCKED  連不到來源（被擋、逾時），沒辦法檢查
退出碼：有 FAIL → 1；沒有 FAIL 但有 BLOCKED → 2；其餘 → 0（UNKNOWN 不擋 commit，但會列出來）。

檢查項目：
- data/*.json 皆可解析；本期 weekly / daybuy 欄位涵蓋上一期的欄位。
- 頁面引用的每張圖都存在而且讀得出來（沒有破圖）；內部連結都存在。
- 舊期數已封存並標示為歷史紀錄；首頁是最新一期。
- 本期頁面沒有截止日已過的項目。
- repo 內沒有 PDF、沒有大檔（> 5 MB）、沒有疑似 token／密碼／個資。
- 新增圖片總大小合理。
- 隨機抽 5 筆官方商品，重新打官網 API 核對貨號與售價（--no-network 可略過）。
- 隨機抽 5 筆賣場目擊：價牌數字自洽（原價－折價＝特價）、照片存在；照片上的數字列為 UNKNOWN 給人目視。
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
STATUSES = ("PASS", "FAIL", "UNKNOWN", "BLOCKED")
MAX_FILE = 5 * 1024 * 1024


def report(name, status, detail=""):
    assert status in STATUSES
    results.append((name, status, detail))
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))


def check(name, ok, detail=""):
    report(name, "PASS" if ok else "FAIL", detail)


def summary(res):
    """回傳 (RESULT 文字, 退出碼)。"""
    n = {s: sum(1 for r in res if r[1] == s) for s in STATUSES}
    if n["FAIL"]:
        head, code = f"FAIL ({n['FAIL']})", 1
    elif n["BLOCKED"]:
        head, code = f"BLOCKED ({n['BLOCKED']})", 2
    else:
        head, code = "PASS", 0
    extra = "、".join(f"{s} {n[s]}" for s in ("UNKNOWN", "BLOCKED") if n[s] and not head.startswith(s))
    return head + (f"（另有 {extra} 項需要人看）" if extra else ""), code


def network_status(ex):
    """連線錯誤分類：被擋、逾時、連不到 → BLOCKED；其他 HTTP 錯誤（如 404 下架）→ UNKNOWN。"""
    code = getattr(ex, "code", None)
    if code in (401, 403, 407, 429) or code is None:
        return "BLOCKED"
    return "UNKNOWN"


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
                        "tag_discount", "tag_sale_price", "human_verified", "review_note"}
            miss = (pk - ck) | ((pik - cik) - optional)
            check(f"{label}資料欄位與上一期一致", not miss, f"缺少：{sorted(miss)}" if miss else os.path.basename(files[-1]))

    pages = [f for f in ("index.html", "black-friday.html", "new.html", "uniqlo.html") if os.path.exists(os.path.join(ROOT, f))]
    html = "".join(open(os.path.join(ROOT, f), encoding="utf-8").read() for f in pages)
    refs = set(re.findall(r'(?:src|data-full|href)="(images/[^"]+)"', html))
    missing = [r for r in refs if not os.path.exists(os.path.join(ROOT, r))]
    broken = []
    try:
        from PIL import Image
        for r in sorted(refs - set(missing)):
            try:
                with Image.open(os.path.join(ROOT, r)) as im:
                    im.verify()
            except Exception:  # noqa: BLE001
                broken.append(r)
    except ImportError:
        pass
    check("頁面圖片皆存在且讀得出來（沒有破圖）", not missing and not broken,
          f"{'、'.join(pages)}：{len(refs)} 張" + (f"；缺 {missing[:5]}" if missing else "") + (f"；壞檔 {broken[:5]}" if broken else ""))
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
    big = [f"{f}（{os.path.getsize(os.path.join(ROOT, f)) / 1048576:.1f} MB）" for f in tracked
           if os.path.isfile(os.path.join(ROOT, f)) and os.path.getsize(os.path.join(ROOT, f)) > MAX_FILE]
    check("沒有大檔（單檔 > 5 MB）", not big, str(big[:5]))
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

    if a.no_network:
        report("抽查 5 筆官方價格與貨號", "UNKNOWN", "--no-network：沒有連官網核對")
    else:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        from scrape_costco import fetch
        sample = random.sample(w["items"], min(5, len(w["items"])))
        diffs, unknown, blocked = [], [], []
        for i in sample:
            try:
                p = json.loads(fetch(i["api_url"], tries=2)[1])
            except Exception as ex:  # noqa: BLE001
                (blocked if network_status(ex) == "BLOCKED" else unknown).append(f"#{i['item_no']}：{ex}")
                print(f"    抽查 #{i['item_no']} {i['product_name'][:24]}：連線失敗（{ex}）")
                continue
            got = (p.get("code"), (p.get("price") or {}).get("value"))
            ok = got == (i["item_no"], i["sale_price"])
            print(f"    抽查 #{i['item_no']} {i['product_name'][:24]}：資料 NT${i['sale_price']:.0f}／官網 NT${got[1]} {'一致' if ok else '不一致'}")
            if not ok:
                diffs.append(i["item_no"])
        if diffs:
            report("抽查 5 筆官方價格與貨號", "FAIL", f"不一致：{diffs}（可能為查核後官網變價）")
        elif blocked:
            report("抽查 5 筆官方價格與貨號", "BLOCKED", "；".join(blocked))
        elif unknown:
            report("抽查 5 筆官方價格與貨號", "UNKNOWN", "查不到（可能已下架）：" + "；".join(unknown))
        else:
            report("抽查 5 筆官方價格與貨號", "PASS")

    check_store_sample(recent, a.today)

    head, code = summary(results)
    print("RESULT:", head)
    sys.exit(code)


def check_store_sample(recent, today):
    """賣場目擊抽查（只抽目前還在頁面上的）：數字自洽、照片存在；照片上的數字程式讀不出來，列給人目視。"""
    if not recent:
        report("抽查 5 筆賣場價牌", "UNKNOWN", "沒有賣場目擊資料")
        return
    d = max(recent, key=lambda x: x["observed_on"])
    if not d.get("human_verified"):
        n = sum(1 for i in d["items"] if not i.get("human_verified"))
        report("賣場目擊已人工核對", "UNKNOWN", f"{d['observed_on']} 還有 {n} 項沒有對照片價牌核對（價格、截止日以照片為準）")
    else:
        report("賣場目擊已人工核對", "PASS", d["observed_on"])
    live = [i for i in d["items"] if not i.get("ends_on") or i["ends_on"] >= today]
    sample = random.sample(live, min(5, len(live)))
    bad = []
    for i in sample:
        if not os.path.exists(os.path.join(ROOT, i["image"])):
            bad.append(f"#{i['item_no']} 缺照片")
        b, c, s = (i.get(k) for k in ("tag_base_price", "tag_discount", "tag_sale_price"))
        if None in (b, c, s):
            b, c, s = (i.get(k) for k in ("caption_base_price", "caption_discount", "caption_sale_price"))
        if None not in (b, c, s) and abs(b - c - s) > 0.5:
            bad.append(f"#{i['item_no']} {b:g}−{c:g}≠{s:g}")
        if s is not None and i.get("sale_price") is not None and abs(s - i["sale_price"]) > 0.5:
            bad.append(f"#{i['item_no']} 價牌 {s:g}／資料 {i['sale_price']:g}")
        price = f"NT${i['sale_price']:.0f}" if i.get("sale_price") is not None else "無價格（請點圖看價牌）"
        print(f"    抽查 #{i['item_no']} {i['product_name'][:20]}：{price}，截止 {i.get('ends_on') or '未核實'}，照片 {i['image']}")
    if bad:
        report("抽查 5 筆賣場價牌（資料自洽）", "FAIL", "；".join(bad))
    else:
        report("抽查 5 筆賣場價牌（資料自洽）", "PASS")
    report("抽查 5 筆賣場價牌（照片上的數字）", "UNKNOWN", "程式不判讀價牌文字，請打開上面列的照片目視核對")


if __name__ == "__main__":
    main()
