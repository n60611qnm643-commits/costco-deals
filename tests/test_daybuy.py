"""今購目擊：正文節點 → 商品資料（網頁與 PDF 共用的 build_record）、截止日沿用。"""
import datetime as dt
import unittest
from unittest import mock

from helpers import ROOT  # noqa: F401  （設定 sys.path）

import build_site
import scrape_daybuy as sd


def img(n):
    return {"img": f"https://example.invalid/photo{n}.jpg"}


def txt(t):
    return {"text": t}


NODES = [
    txt("今購百科 導覽"), img(0),
    txt("測試賣場 1/10 週六現場優惠情報，需要追蹤最新優惠可加入社群"),
    img(1), txt("測試牌 冷凍水餃 #100001"),
    img(2), img(3), txt("測試牌 洗衣精 #100002"),
    img(4), txt("測試牌 咖啡豆 #100003 原價：500元 折價：100元 特價：400元"),
    img(5), txt("測試牌 毛巾 #100004 原價：300元 折價：50元 特價：200元"),  # 對不上：300-50≠200
    img(6), txt("測試牌 冷凍水餃 #100001"),  # 重複
    img(7),  # 沒有圖說
    txt("美式賣場最速報 Telegram 開放加入"),
    # 文章下方別篇文章的預覽：不能當成正文起點
    txt("測試賣場 1/13 週二賣場優惠目擊情報搶先版!! 這次的優惠共有99項特價商品"),
    txt("另一篇 商品 #999999"),
]


def build(nodes):
    with mock.patch.object(sd, "save_photo", return_value=((100, 80), 1234)), \
         mock.patch.object(sd, "guess_category", return_value="📦 其他"):
        return sd.build_record(nodes, title="測試賣場 2026/01/10(六) 現場優惠情報", url="https://example.invalid/a/",
                               obs="2026-01-10", processed=dt.datetime(2026, 1, 11), source_files=[],
                               source="測試", how="測試")


class BuildRecordTest(unittest.TestCase):
    def setUp(self):
        self.out = build(NODES)
        self.by = {i["item_no"]: i for i in self.out["items"]}

    def test_items_and_start(self):
        self.assertEqual(sorted(self.by), ["100001", "100002", "100003", "100004"])
        self.assertIsNone(self.out["article_claimed_item_count"])  # 預覽裡的「共有 99 項」不算

    def test_no_online_price_fill_and_no_end_date(self):
        self.assertIsNone(self.by["100001"]["sale_price"])
        self.assertIn("不以線上價格代填", self.by["100001"]["price_note"])
        for i in self.out["items"]:
            self.assertIsNone(i["ends_on"])
            self.assertEqual(i["channel"], "賣場目擊（非官方整理）")

    def test_caption_prices(self):
        self.assertEqual(self.by["100003"]["sale_price"], 400)
        self.assertIsNone(self.by["100004"]["sale_price"])  # 圖說價格對不上就留空
        self.assertIn("圖說價格不一致", self.out["notice"])

    def test_multi_photo_group_takes_last(self):
        self.assertEqual(self.by["100002"]["source_image_url"], "https://example.invalid/photo3.jpg")
        self.assertIn("2 張照片對 1 則圖說", self.out["notice"])

    def test_duplicates_and_uncaptioned_excluded(self):
        self.assertIn("#100001 重複出現", self.out["notice"])
        self.assertNotIn("999999", self.by)
        self.assertTrue(any("無圖說" in e["reason"] for e in self.out["excluded"]))

    def test_claimed_count_mismatch_in_notice(self):
        nodes = NODES[:2] + [txt("這次的優惠共有5項特價商品")] + NODES[3:]
        out = build(nodes)
        self.assertEqual(out["article_claimed_item_count"], 5)
        self.assertIn("文章宣稱 5 項，實際收錄 4", out["notice"])


class InheritEndsTest(unittest.TestCase):
    def test_unverified_day_inherits_verified_end(self):
        old = {"observed_on": "2026-01-03", "human_verified": True,
               "items": [{"item_no": "1", "ends_on": "2026-01-08"}, {"item_no": "2", "ends_on": None}]}
        new = {"observed_on": "2026-01-10", "human_verified": False,
               "items": [{"item_no": "1", "ends_on": None}, {"item_no": "2", "ends_on": None},
                         {"item_no": "3", "ends_on": None, "human_verified": True}]}
        build_site.inherit_ends([new, old])
        by = {i["item_no"]: i for i in new["items"]}
        self.assertEqual(by["1"]["ends_on"], "2026-01-08")
        self.assertIn("沿用 1/3", by["1"]["date_note"])
        self.assertIsNone(by["2"]["ends_on"])
        self.assertIsNone(by["3"]["ends_on"])

    def test_verified_day_not_changed(self):
        old = {"observed_on": "2026-01-03", "human_verified": True, "items": [{"item_no": "1", "ends_on": "2026-01-08"}]}
        new = {"observed_on": "2026-01-10", "human_verified": True, "items": [{"item_no": "1", "ends_on": None}]}
        build_site.inherit_ends([old, new])
        self.assertIsNone(new["items"][0]["ends_on"])


if __name__ == "__main__":
    unittest.main()
