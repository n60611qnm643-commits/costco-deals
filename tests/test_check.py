"""檢查結果的四種狀態不混在一起。"""
import unittest
import urllib.error

from helpers import ROOT  # noqa: F401

import check_site


class SummaryTest(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(check_site.summary([("a", "PASS", "")]), ("PASS", 0))
        self.assertEqual(check_site.summary([("a", "PASS", ""), ("b", "UNKNOWN", "")]), ("PASS（另有 UNKNOWN 1 項需要人看）", 0))
        self.assertEqual(check_site.summary([("a", "BLOCKED", ""), ("b", "UNKNOWN", "")])[1], 2)
        self.assertEqual(check_site.summary([("a", "FAIL", ""), ("b", "BLOCKED", "")]), ("FAIL (1)（另有 BLOCKED 1 項需要人看）", 1))

    def test_network_status(self):
        err = lambda c: urllib.error.HTTPError("u", c, "x", {}, None)  # noqa: E731
        self.assertEqual(check_site.network_status(err(403)), "BLOCKED")
        self.assertEqual(check_site.network_status(err(429)), "BLOCKED")
        self.assertEqual(check_site.network_status(err(404)), "UNKNOWN")
        self.assertEqual(check_site.network_status(TimeoutError("timed out")), "BLOCKED")


if __name__ == "__main__":
    unittest.main()
