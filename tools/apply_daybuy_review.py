#!/usr/bin/env python3
"""把人工核對價牌的結果（tools/manual/daybuy-<日期>-verified.json）套用到 data/daybuy-<日期>.json。

用法：python3 tools/apply_daybuy_review.py 2026-12-19

核對檔格式（只填價牌照片上看得到的；看不清楚就不要填）：
{
  "items": {
    "118583": {                         ← 自動資料裡的貨號
      "item_no": "118584",              ← 價牌貨號跟圖說不同時才填（以價牌為準）
      "product_name": "…",              ← 要更正品名才填
      "base": 245, "disc": 50, "sale": 195,
      "unit": "每公斤",                  ← 計價單位，沒有就省略
      "ends_on": "2026-12-20",          ← 價牌上看得到的截止日
      "crop": [0.05, 0.55, 0.60, 0.95], ← 價牌在照片中的位置（左, 上, 右, 下，比例 0–1）；省略就用整張照片
      "note": "…"
    }
  },
  "remove": {"123456": "照片無法確認是哪個商品"}
}

規則：
- 不連網：直接用已存的照片裁切，原照片改名為 <貨號>-photo.jpg 留作陳列照（重跑不會重複裁切）。
- 原價－折價必須等於特價，對不上就停下來，請重新看價牌。不會用線上價代填。
- 沒填截止日的標示「未能可靠核實」。
- 每一項都核對過（填在 items 或 remove）才標 human_verified，否則 notice 寫出還沒核對的數量。
"""
import argparse
import datetime as dt
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from scrape_daybuy import save_photo  # noqa: E402

DATE_NOTE_OK = "價牌優惠截止日人工判讀；售完及分店條件仍以現場為準。"
DATE_NOTE_NA = "價牌截止日在照片上看不清楚，未能可靠核實。"


def fail(msg):
    sys.exit(f"核對檔有問題：{msg}")


def num(v, what, code):
    if v is None:
        return None
    if not isinstance(v, (int, float)) or v < 0:
        fail(f"#{code} 的 {what} 應該是數字：{v!r}")
    return float(v)


def recrop(it, crop, new_code, root):
    """主圖改成價牌裁切圖；原照片留作 <貨號>-photo.jpg。"""
    full = os.path.join(root, it["image"])
    d_full, d_thumb = os.path.dirname(full), os.path.dirname(os.path.join(root, it["thumbnail"]))
    photo = os.path.join(d_full, f"{new_code}-photo.jpg")
    photo_t = os.path.join(d_thumb, f"{new_code}-photo.jpg")
    if not os.path.exists(photo):
        shutil.copyfile(full, photo)
        shutil.copyfile(os.path.join(root, it["thumbnail"]), photo_t)
    fp, tp = os.path.join(d_full, f"{new_code}.jpg"), os.path.join(d_thumb, f"{new_code}.jpg")
    (w, h), size = save_photo(photo, fp, tp, crop=crop)
    it.update({"image": os.path.relpath(fp, root), "thumbnail": os.path.relpath(tp, root),
               "width": w, "height": h, "size_bytes": size})
    extra = {"image": os.path.relpath(photo, root), "thumbnail": os.path.relpath(photo_t, root),
             "source_image_url": it.get("source_image_url")}
    it["extra_images"] = [extra] + [x for x in it.get("extra_images", []) if x["image"] != extra["image"]]


def rename_images(it, new_code, root):
    """更正貨號時，圖檔也改成新貨號。"""
    for key in ("image", "thumbnail"):
        old = os.path.join(root, it[key])
        new = os.path.join(os.path.dirname(old), f"{new_code}.jpg")
        if old != new and os.path.exists(old):
            os.replace(old, new)
        it[key] = os.path.relpath(new, root)


def apply(d, rv, root=ROOT):
    if "items" not in rv:
        fail("這是舊格式（12/01、12/03 那兩期用過，已經套用完畢），請改用 items／remove 格式")
    # 重跑時：已更正的項目用圖說上的原始貨號對應，已移除的略過
    orig = lambda i: i.get("source_item_no_from_caption") or i["item_no"]  # noqa: E731
    gone = {e["item_no"]: e for e in d.get("excluded", []) if e.get("removed_in_review")}
    known = {orig(i) for i in d["items"]} | set(gone)
    unknown = sorted((set(rv["items"]) | set(rv.get("remove", {}))) - known)
    if unknown:
        fail(f"自動資料裡沒有這些貨號：{unknown}")
    revived = sorted(c for c in gone if c not in rv.get("remove", {}))
    if revived:
        fail(f"{revived} 先前已移除，照片已不在資料裡；要恢復請重新匯入（ingest_daybuy_pdf.py --force）")
    out, removed = [], [{"item_no": c, "reason": gone[c]["reason"].removeprefix("人工核對後移除：")} for c in gone]
    for it in d["items"]:
        code = orig(it)
        cur = it["item_no"]
        if code in rv.get("remove", {}):
            removed.append({"item_no": code, "reason": rv["remove"][code]})
            continue
        r = rv["items"].get(code)
        if r is None:
            out.append(it)
            continue
        it = dict(it)
        new_code = str(r.get("item_no") or code)
        base, disc, sale = (num(r.get(k), k, code) for k in ("base", "disc", "sale"))
        if None not in (base, disc, sale) and abs(base - disc - sale) > 0.5:
            fail(f"#{code} 原價 {base:g} − 折價 {disc:g} ≠ 特價 {sale:g}，請重新看價牌")
        if sale is None and base is not None and disc is not None:
            sale = base - disc
        end = r.get("ends_on")
        if end:
            try:
                dt.date.fromisoformat(end)
            except ValueError:
                fail(f"#{code} 截止日格式要是 YYYY-MM-DD：{end!r}")
        if new_code != cur:
            rename_images(it, new_code, root)
        if r.get("crop"):
            c = r["crop"]
            if len(c) != 4 or not (0 <= c[0] < c[2] <= 1 and 0 <= c[1] < c[3] <= 1):
                fail(f"#{code} crop 要是 [左, 上, 右, 下]，比例 0–1：{c!r}")
            recrop(it, c, new_code, root)
        if new_code != code:
            it["source_item_no_from_caption"] = code
            it["item_no"], it["item_nos"] = new_code, [new_code]
            it["match_note"] = f"圖說寫 #{code}，依照片價牌更正為 #{new_code}。"
        else:
            if cur != code:  # 先前更正過、這次改回圖說貨號
                it.pop("source_item_no_from_caption", None)
                it["item_no"], it["item_nos"] = code, [code]
            it["match_note"] = "貨號已與照片價牌人工核對一致。"
        if r.get("product_name"):
            it.setdefault("source_product_name_from_caption", it["product_name"])
            it["product_name"] = r["product_name"]
        it.update({"tag_base_price": base, "tag_discount": disc, "tag_sale_price": sale})
        if base is not None and it.get("caption_base_price") is None:
            it["caption_base_price"] = base
        it["sale_price"], it["discount"] = sale, disc
        it["price_source"] = "照片價牌人工判讀" if sale is not None else None
        if r.get("unit"):
            it["price_unit"] = r["unit"]
        unit = f"價格為{r['unit']}計價，" if r.get("unit") else ""
        it["price_note"] = (f"{unit}由照片價牌人工判讀，請點圖確認；不以線上價格代填。" if sale is not None else
                            "價牌數字在照片上看不清楚，請點圖查看原始價牌；不以線上價格代填。")
        it["ends_on"] = end or None
        it["date_note"] = DATE_NOTE_OK if end else DATE_NOTE_NA
        if r.get("note"):
            it["review_note"] = r["note"]
        it["human_verified"] = True
        out.append(it)

    pending = sum(1 for i in out if not i.get("human_verified"))
    d["items"] = out
    d["identified_product_group_count"] = len(out)
    d["excluded"] = [e for e in d.get("excluded", []) if not e.get("removed_in_review")] + [
        {"item_no": x["item_no"], "reason": f"人工核對後移除：{x['reason']}", "removed_in_review": True} for x in removed]
    d["human_verified"] = pending == 0
    base_notice = d.get("notice", "").split(" 人工核對：")[0]
    with_end = sum(1 for i in out if i.get("human_verified") and i.get("ends_on"))
    d["notice"] = (base_notice + f" 人工核對：{len(out) - pending} 項已對照片價牌核對（{with_end} 項有截止日），"
                   f"移除 {len(removed)} 項" + (f"，還有 {pending} 項未核對" if pending else "") + "。")
    return d, pending


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("date")
    a = ap.parse_args()
    dpath = os.path.join(ROOT, "data", f"daybuy-{a.date}.json")
    rpath = os.path.join(ROOT, "tools", "manual", f"daybuy-{a.date}-verified.json")
    for p in (dpath, rpath):
        if not os.path.exists(p):
            sys.exit(f"找不到 {os.path.relpath(p, ROOT)}")
    d = json.load(open(dpath, encoding="utf-8"))
    rv = json.load(open(rpath, encoding="utf-8"))
    d, pending = apply(d, rv)
    with open(dpath, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"{len(d['items'])} 項；未核對 {pending} 項；human_verified={d['human_verified']}", file=sys.stderr)


if __name__ == "__main__":
    main()
