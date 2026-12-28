"""人工核對套用：裁切價牌、更正貨號、移除、重跑、錯誤輸入。全部是假資料與程式產生的圖片。"""
import json
import os
import shutil
import unittest

from helpers import fake_jpeg, tmp_root

from PIL import Image

import apply_daybuy_review as rv


def make_day(root):
    items = []
    for code in ("200001", "200002", "200003", "200004"):
        full = fake_jpeg(os.path.join(root, "images", "full", "2026-01-10", f"{code}.jpg"))
        fake_jpeg(os.path.join(root, "images", "thumb", "2026-01-10", f"{code}.jpg"), (240, 180))
        items.append({"item_no": code, "item_nos": [code], "product_name": f"測試商品 {code}",
                      "image": os.path.relpath(full, root), "thumbnail": f"images/thumb/2026-01-10/{code}.jpg",
                      "source_image_url": "https://example.invalid/x.jpg", "extra_images": [],
                      "caption_base_price": None, "sale_price": None, "discount": None, "ends_on": None})
    return {"observed_on": "2026-01-10", "human_verified": False, "notice": "自動擷取。", "excluded": [], "items": items}


REVIEW = {"items": {"200001": {"base": 500, "disc": 100, "sale": 400, "ends_on": "2026-01-18", "unit": "每公斤",
                               "crop": [0.0, 0.5, 1.0, 1.0]},
                    "200002": {"item_no": "200009", "sale": 199},
                    "200003": {"base": 300, "disc": 50}},
          "remove": {"200004": "照片無法確認是哪個商品"}}


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.root = tmp_root()
        self.d = make_day(self.root)

    def tearDown(self):
        shutil.rmtree(self.root)

    def run_apply(self, review=REVIEW):
        return rv.apply(json.loads(json.dumps(self.d)), json.loads(json.dumps(review)), root=self.root)

    def test_apply(self):
        d, pending = self.run_apply()
        by = {i["item_no"]: i for i in d["items"]}
        self.assertEqual(pending, 0)
        self.assertTrue(d["human_verified"])
        a = by["200001"]
        self.assertEqual((a["sale_price"], a["discount"], a["ends_on"], a["price_unit"]), (400, 100, "2026-01-18", "每公斤"))
        # 裁切：只留下半（白色），原照片留作陳列照
        with Image.open(os.path.join(self.root, a["image"])) as im:
            self.assertEqual(im.size, (800, 300))
            self.assertGreater(min(im.getpixel((10, 10))), 240)
        self.assertEqual(a["extra_images"][0]["image"], "images/full/2026-01-10/200001-photo.jpg")
        b = by["200009"]
        self.assertEqual((b["source_item_no_from_caption"], b["image"]), ("200002", "images/full/2026-01-10/200009.jpg"))
        self.assertTrue(os.path.exists(os.path.join(self.root, b["image"])))
        self.assertIsNone(b["ends_on"])
        self.assertIn("未能可靠核實", b["date_note"])
        self.assertEqual(by["200003"]["sale_price"], 250)  # 原價－折價
        self.assertNotIn("200004", by)
        self.assertTrue(any(e.get("item_no") == "200004" for e in d["excluded"]))

    def test_rerun_is_stable(self):
        d1, _ = self.run_apply()
        self.d = d1
        d2, _ = self.run_apply()
        self.assertEqual([i["item_no"] for i in d1["items"]], [i["item_no"] for i in d2["items"]])
        self.assertEqual(sum(1 for e in d2["excluded"] if e.get("removed_in_review")), 1)
        with Image.open(os.path.join(self.root, "images/full/2026-01-10/200001.jpg")) as im:
            self.assertEqual(im.size, (800, 300))  # 沒有被裁第二次

    def test_partial_review_not_verified(self):
        d, pending = self.run_apply({"items": {"200001": {"sale": 400}}})
        self.assertEqual(pending, 3)
        self.assertFalse(d["human_verified"])
        self.assertIn("還有 3 項未核對", d["notice"])

    def test_bad_input_stops(self):
        for bad in ({"items": {"200001": {"base": 500, "disc": 100, "sale": 390}}},
                    {"items": {"200001": {"ends_on": "1/18"}}},
                    {"items": {"999999": {"sale": 1}}},
                    {"items": {"200001": {"crop": [0.5, 0.5, 0.2, 1]}}},
                    {"ends_1206": []}):
            with self.assertRaises(SystemExit, msg=bad):
                self.run_apply(bad)


if __name__ == "__main__":
    unittest.main()
