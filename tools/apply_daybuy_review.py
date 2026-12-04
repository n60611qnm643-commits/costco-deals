#!/usr/bin/env python3
"""把人工價牌核對結果（tools/manual/daybuy-<日期>-verified.json）套用到 data/daybuy-<日期>.json。

自動擷取只能依文章順序把「圖說前的照片」配給圖說；實際上同一組照片常混有別的商品、
陳列照或沒有圖說的價牌。這支程式依人工核對結果：
- 主圖改用該貨號價牌所在的照片，額外照片只保留同商品的陳列照；
- 依價牌更正貨號、補上看得到的截止日、計價單位；
- 補收照片上價牌清楚、但原文沒有圖說的商品；
- 重算文章宣稱數與實際收錄數的差異說明。

用法：python3 tools/apply_daybuy_review.py 2026-12-01 --nodes <daybuy_render 輸出.json>
"""
import argparse
import json
import os
import re
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from scrape_daybuy import KEYWORDS, save_photo  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date")
    ap.add_argument("--nodes", required=True)
    a = ap.parse_args()
    dpath = os.path.join(ROOT, "data", f"daybuy-{a.date}.json")
    d = json.load(open(dpath, encoding="utf-8"))
    rv = json.load(open(os.path.join(ROOT, "tools", "manual", f"daybuy-{a.date}-verified.json"), encoding="utf-8"))
    nodes = json.load(open(a.nodes, encoding="utf-8"))["nodes"]
    full_dir = os.path.join(ROOT, "images", "full", a.date)
    thumb_dir = os.path.join(ROOT, "images", "thumb", a.date)

    # 清掉舊的自動配圖，依核對結果重新存
    for f in os.listdir(full_dir):
        os.remove(os.path.join(full_dir, f))
    for f in os.listdir(thumb_dir):
        os.remove(os.path.join(thumb_dir, f))

    def store(node, name):
        url = nodes[node]["img"]
        fp, tp = os.path.join(full_dir, f"{name}.jpg"), os.path.join(thumb_dir, f"{name}.jpg")
        (w, h), size = save_photo(url, fp, tp)
        return {"image": os.path.relpath(fp, ROOT), "thumbnail": os.path.relpath(tp, ROOT),
                "source_image_url": url, "width": w, "height": h, "size_bytes": size, "node": node}

    def tag_node(caption_idx):
        for k in range(caption_idx - 1, -1, -1):
            if "img" in nodes[k]:
                return k
        raise ValueError(caption_idx)

    def category(name):
        up = name.upper()
        for c, kws in KEYWORDS:
            if any(k in up for k in kws.split()):
                return c
        return "📦 其他"

    ends1206 = set(rv["ends_1206"])
    out = []
    for it in d["items"]:
        code = it["item_no"]
        fix = rv["code_fix"].get(code)
        tn = rv.get("tag_override", {}).get(code) or tag_node(it["source_node_index"])
        name = fix["item_no"] if fix else code
        main_img = store(tn, name)
        extras = [store(n, f"{name}-{k}") for k, n in enumerate(rv["extra_nodes"].get(code, []), 2)]
        it.update({k: main_img[k] for k in ("image", "thumbnail", "source_image_url", "width", "height", "size_bytes")})
        it["source_tag_node"] = tn
        it["extra_images"] = [{k: x[k] for k in ("image", "thumbnail", "source_image_url")} for x in extras]
        if fix:
            it["source_item_no_from_caption"] = code
            it["item_no"] = fix["item_no"]
            it["item_nos"] = [fix["item_no"]]
            it["source_product_name_from_caption"] = it["product_name"]
            it["product_name"] = fix["product_name"]
            it["match_note"] = fix["note"]
        else:
            it["match_note"] = "貨號已與照片價牌人工核對一致。"
        if code in rv["low_confidence"]:
            it["match_note"] = rv["low_confidence"][code]
        end = rv["ends_other"].get(code) or ("2026-12-06" if code in ends1206 else None)
        it["ends_on"] = end
        it["date_note"] = ("價牌優惠截止日人工判讀；售完及分店條件仍以現場為準。" if end
                           else "未能從照片可靠核實截止日期，不推定優惠有效期間。")
        if code in rv["price_unit"]:
            it["price_unit"] = rv["price_unit"][code]
            it["price_note"] = f"價格為{rv['price_unit'][code]}計價，取自今購圖說，請點圖以價牌照片為準；不以線上價格代填。"
        if it["category"] == "📦 其他":
            it["category"] = category(it["product_name"])
        it["category"] = rv.get("category_override", {}).get(it["item_no"], it["category"])
        out.append(it)

    obs = d["observed_on"]
    for add in rv["added"]:
        img = store(add["node"], add["item_no"])
        has_price = add["sale"] is not None
        out.append({
            "item_no": add["item_no"], "item_nos": [add["item_no"]], "product_name": add["product_name"],
            "category": add["category"], "channel": "賣場目擊（非官方整理）", "observed_on": obs,
            "source_node_index": add["node"], "source_tag_node": add["node"], "source_caption": None,
            "image": img["image"], "thumbnail": img["thumbnail"], "source_image_url": img["source_image_url"],
            "extra_images": [], "width": img["width"], "height": img["height"], "size_bytes": img["size_bytes"],
            "caption_base_price": None, "caption_discount": None, "caption_sale_price": None,
            "tag_base_price": add["base"], "tag_discount": add["disc"], "tag_sale_price": add["sale"],
            "sale_price": add["sale"], "discount": add["disc"],
            "price_source": "照片價牌人工判讀（今購未附圖說）" if has_price else None,
            "ends_on": add["ends_on"],
            "date_note": ("價牌優惠截止日人工判讀；售完及分店條件仍以現場為準。" if add["ends_on"]
                          else "未能從照片可靠核實截止日期，不推定優惠有效期間。"),
            "match_note": "今購文章未附圖說，貨號與品名由照片價牌人工判讀。",
            "price_note": ("價格由照片價牌人工判讀，請點圖確認；不以線上價格代填。" if has_price else
                           "價牌數字過小未能可靠判讀，請點圖查看原始價牌；不以線上價格代填。"),
            "availability_note": "目擊紀錄不代表今日仍有效或有庫存。",
            "source_url": d["source_url"],
        })
    # base price for display: caption_base_price or tag_base_price
    for it in out:
        if it.get("caption_base_price") is None and it.get("tag_base_price") is not None:
            it["caption_base_price"] = it["tag_base_price"]

    d["items"] = out
    d["identified_product_group_count"] = len(out)
    d["excluded"] = [e for e in d["excluded"] if "無圖說" not in e["reason"]]
    for e in rv["excluded"]:
        d["excluded"].append({"node_range": [e["node"], e["node"]], "reason": e["reason"]})
    n_cap = sum(1 for i in out if i.get("source_caption"))
    n_add = len(out) - n_cap
    d["notice"] = (
        f"來源為今購百科文章「{d['article_title']}」，以 Chromium 擷取正文照片與圖說後，逐張人工核對價牌。"
        f"文章宣稱 {d['article_claimed_item_count']} 項；收錄 {len(out)} 項＝有圖說 {n_cap} 項＋照片價牌清楚但無圖說 {n_add} 項"
        "。差異來自原文計數方式與未能核實的照片（見 excluded）。"
        + "".join(f"圖說 #{k} 與照片價牌不符，已依價牌更正為 #{v['item_no']}。" for k, v in rv["code_fix"].items())
        + 
"同組多張照片時，主圖採該貨號價牌所在照片，陳列照另列；混入的其他商品價牌另立項目。"
        "截止日僅填價牌上看得到者；價格取自今購圖說或價牌判讀，網頁一律標示以價牌照片為準。"
    )
    with open(dpath, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"{len(out)} items（圖說 {n_cap}＋補收 {n_add}）")


if __name__ == "__main__":
    main()
