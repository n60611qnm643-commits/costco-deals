"""本機 PDF 匯入：用 Chromium 臨時產生假 PDF（不進 repo），測頁首頁尾、跨頁圖說、裝飾小圖。
缺 node／Playwright／poppler 時略過。"""
import base64
import datetime as dt
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from helpers import ROOT, jpeg_bytes

import ingest_daybuy_pdf as ip
import scrape_daybuy as sd

JS = r"""
const { chromium } = require('playwright');
(async () => {
  const [src, pdf] = process.argv.slice(2);
  const b = await chromium.launch(); const p = await b.newPage();
  await p.goto('file://' + src);
  await p.pdf({ path: pdf, format: 'A4', displayHeaderFooter: true, margin: { top: '40px', bottom: '40px' },
    headerTemplate: '<div style="font-size:8px;width:100%">1/10/26, 3:04 PM 測試賣場 2026/01/10(六) 現場優惠情報</div>',
    footerTemplate: '<div style="font-size:8px;width:100%">https://www.daybuy.tw/costco/123456/ <span class="pageNumber"></span>/<span class="totalPages"></span></div>' });
  await b.close();
})();
"""


def can_run():
    if not (shutil.which("node") and shutil.which("pdftohtml") and shutil.which("pdfinfo")):
        return False
    r = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, cwd=ROOT)
    return r.returncode == 0


@unittest.skipUnless(can_run(), "需要 node、Playwright 與 poppler-utils")
class PdfIngestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="costco-pdf-test-")
        imgs = [base64.b64encode(jpeg_bytes((400 + k, 300))).decode() for k in range(4)]
        tiny = base64.b64encode(jpeg_bytes((20, 20))).decode()
        tag = lambda k: f'<img src="data:image/jpeg;base64,{imgs[k]}" style="width:500px">'  # noqa: E731
        html = ("<!doctype html><meta charset='utf-8'><body style='font:16px sans-serif'>"
                "<h1>測試賣場 2026/01/10(六) 現場優惠情報</h1><p>開頭說明：需要追蹤最新優惠可加入社群</p>"
                f"<img src='data:image/jpeg;base64,{tiny}' style='width:16px'>"
                f"{tag(0)}<p>TESTBRAND 測試冷凍水餃 #100001</p>"
                f"{tag(1)}<p style='break-before:page'>TESTBRAND 測試洗衣精 #100002</p>"  # 圖說在新的一頁最上面
                f"{tag(2)}<p>TESTBRAND 測試咖啡豆 #100003<br>原價：500元<br>折價：100元<br>特價：400元</p>"
                f"{tag(3)}<p>TESTBRAND 測試毛巾 #100004</p><p>美式賣場最速報 Telegram 開放加入</p></body>")
        src = os.path.join(cls.tmp, "a.html")
        with open(src, "w", encoding="utf-8") as f:
            f.write(html)
        js = os.path.join(cls.tmp, "print.js")
        with open(js, "w", encoding="utf-8") as f:
            f.write(JS)
        cls.pdf = os.path.join(cls.tmp, "fake.pdf")
        paths = [os.environ.get("NODE_PATH"), os.path.join(ROOT, "node_modules")]  # workflow 裝在 repo 的 node_modules
        env = dict(os.environ, NODE_PATH=os.pathsep.join(p for p in paths if p))
        subprocess.run(["node", js, src, cls.pdf], check=True, cwd=ROOT, env=env)
        cls.nodes, cls.urls, cls.first, cls.excl = ip.pdfs_to_nodes([cls.pdf], os.path.join(cls.tmp, "work"))
        with mock.patch.object(sd, "save_photo", return_value=((100, 80), 1)), \
             mock.patch.object(sd, "guess_category", return_value="📦 其他"):
            cls.out = sd.build_record(cls.nodes, title="測試賣場 2026/01/10(六) 現場優惠情報", url=cls.urls[0],
                                      obs="2026-01-10", processed=dt.datetime(2026, 1, 11),
                                      source_files=[sd.pdf_meta(cls.pdf, "測試")], source="測試", how="測試")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_url_from_footer(self):
        self.assertEqual(self.urls[0], "https://www.daybuy.tw/costco/123456/")
        texts = " ".join(n.get("text", "") for n in self.nodes)
        self.assertNotIn("3:04 PM", texts)  # 頁首被拿掉

    def test_items(self):
        by = {i["item_no"]: i for i in self.out["items"]}
        self.assertEqual(sorted(by), ["100001", "100002", "100003", "100004"])  # 頁面最上面的圖說也有收
        self.assertEqual(by["100003"]["sale_price"], 400)
        self.assertIsNone(by["100001"]["sale_price"])
        self.assertEqual(by["100001"]["source_file"], "fake.pdf")
        self.assertIsInstance(by["100002"]["source_page_local"], int)

    def test_tiny_image_excluded_and_meta(self):
        self.assertTrue(any("裝飾小圖" in e["reason"] for e in self.excl))
        f = self.out["source_files"][0]
        self.assertEqual((f["file"], len(f["sha256"])), ("fake.pdf", 64))
        self.assertGreaterEqual(f["page_count"], 2)


if __name__ == "__main__":
    unittest.main()
