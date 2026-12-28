import json
import os
import shutil
import unittest

from helpers import tmp_root, write_json

import archive


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

PAGE = ('<!doctype html><html><head><title>Costco 本週優惠｜2026/01/05–01/11</title></head><body class="x">'
        '<article class="card a"></article><article class="card b"></article>'
        '<p class="when-row urgent"><b>1/06・剩 1 天</b></p><p class="when-row urgent"><b>1/05・今天截止</b></p>'
        '<footer><a href="data/weekly-2026-01-05.json">查核資料</a></footer>'
        '<script>var x=1;</script><script>var KEY="dealsnote.prefs.v1";</script></body></html>')


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.root = tmp_root()
        write(os.path.join(self.root, "index.html"), PAGE)
        write_json(os.path.join(self.root, "data", "weekly-2026-01-05.json"), {"week_start": "2026-01-05", "week_end": "2026-01-11"})
        write_json(os.path.join(self.root, "data", "site.json"), {"archives": []})

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_same_week_not_archived(self):
        self.assertIsNone(archive.archive(self.root, log=lambda s: None))
        self.assertFalse(os.path.exists(os.path.join(self.root, "archive-2026-01-05.html")))

    def test_new_week_archives_once(self):
        write_json(os.path.join(self.root, "data", "weekly-2026-01-12.json"), {"week_start": "2026-01-12"})
        self.assertEqual(archive.archive(self.root, log=lambda s: None), "archive-2026-01-05.html")
        self.assertIsNone(archive.archive(self.root, log=lambda s: None))  # 重跑不重複
        with open(os.path.join(self.root, "data", "site.json"), encoding="utf-8") as f:
            site = json.load(f)
        self.assertEqual([a["href"] for a in site["archives"]], ["archive-2026-01-05.html"])
        self.assertEqual(site["archives"][0]["label"], "1/5–1/11（2 筆）")

    def test_archive_page_marked_historical(self):
        out = archive.to_archive(PAGE, "2026-01-05", "2026-01-11")
        self.assertIn('class="archive-banner"', out)
        self.assertIn("不是目前的優惠", out)
        self.assertIn('content="noindex"', out)
        self.assertIn("<title>【封存 1/5–1/11】", out)
        self.assertNotIn("dealsnote.prefs", out)  # 拿掉為你推薦
        self.assertIn("var x=1;", out)  # 其他程式保留
        self.assertNotIn("剩 1 天", out)
        self.assertNotIn("今天截止", out)
        self.assertNotIn("when-row urgent", out)

    def test_page_without_week_link_is_skipped(self):
        write(os.path.join(self.root, "index.html"), "<html><body></body></html>")
        write_json(os.path.join(self.root, "data", "weekly-2026-01-12.json"), {})
        self.assertIsNone(archive.archive(self.root, log=lambda s: None))


if __name__ == "__main__":
    unittest.main()
