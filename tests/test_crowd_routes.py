"""人潮回報網址（/api/crowd/...）和按鈕畫面的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_crowd_routes -v

用暫存的 reports.db、reviews.db，店家資料換成固定的兩間店，不會碰到真正的資料，也不用連網路。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 讓 tests/ 裡 import 得到專案的檔案
import app as food_app  # noqa: E402
import report_service  # noqa: E402
import report_store  # noqa: E402

# 店家 2 沒填營業時間（無法判斷有沒有營業，照收），所以不管什麼時候跑測試都能回報成功
FAKE_SHOPS = pd.DataFrame({
    "shop_id": [1, 2], "name": ["測試便當", "測試麵店"], "tags": ["便當", "麵類"],
    "hours": ["11:00-14:00", None], "closed_days": [None, None], "price_min": [80, None],
    "price_max": [120, None], "address": [None, None], "area": ["小吃部", None],
    "building": [None, None], "note": [None, None], "place_id": [None, None],
    "lat": [None, None], "lon": [None, None],
})


class CrowdRoutesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REPORTS_DB_PATH"] = str(Path(self.tmp.name) / "reports.db")
        os.environ["REVIEWS_DB_PATH"] = str(Path(self.tmp.name) / "reviews.db")
        self.patcher = patch("app.load_restaurants", return_value=FAKE_SHOPS.copy())
        self.patcher.start()
        report_service.clear_crowd_cache()
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        self.patcher.stop()
        del os.environ["REPORTS_DB_PATH"], os.environ["REVIEWS_DB_PATH"]
        self.tmp.cleanup()

    def token(self):
        """打開店家頁，拿到 session 裡的 csrf_token（crowd.js 是從 <body data-csrf-token> 拿同一個值）。"""
        self.client.get("/shop/2")
        with self.client.session_transaction() as s:
            return s["_csrf_token"]

    def send(self, shop_id=2, **fields):
        data = {"csrf_token": self.token()}
        data.update(fields)
        return self.client.post(f"/api/crowd/{shop_id}", data=data)

    def test_buttons_on_shop_page_and_cards(self):
        shop_html = self.client.get("/shop/2").get_data(as_text=True)
        self.assertIn('data-crowd-shop="2"', shop_html)
        self.assertIn("crowd.js", shop_html)
        for text in ("現在人多嗎？", ">空<", ">普通<", ">擠<"):
            self.assertIn(text, shop_html)
        cards_html = self.client.get("/info?all=1").get_data(as_text=True)
        self.assertIn('data-crowd-shop="1"', cards_html)
        self.assertIn('data-crowd-shop="2"', cards_html)
        self.assertIn("crowd.js", cards_html)

    def test_submit_and_fill_wait(self):
        response = self.send(level="3")
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(data["success"])
        self.assertEqual(data["message"], "感謝回報！")

        wait = self.client.post(f"/api/crowd/reports/{data['report_id']}/wait",
                                data={"csrf_token": self.token(), "wait_minutes": "15"})
        self.assertTrue(wait.get_json()["success"])
        self.assertEqual(report_store.get_crowd(data["report_id"])["wait_minutes"], 15)

    def test_same_shop_twice_blocked(self):
        self.assertTrue(self.send(level="2").get_json()["success"])
        response = self.send(level="2")
        self.assertEqual(response.status_code, 400)
        self.assertIn("20 分鐘", response.get_json()["message"])

    def test_closed_shop(self):
        with patch("report_service.is_open_now", return_value=False):
            response = self.send(shop_id=1, level="2")
        self.assertEqual(response.get_json()["message"], "這間店目前沒營業")

    def test_bad_requests(self):
        self.assertEqual(self.client.post("/api/crowd/2", data={"level": "2"}).status_code, 400)   # 沒有 CSRF
        self.assertEqual(self.send(shop_id=999, level="2").status_code, 404)                      # 沒這間店
        self.assertFalse(self.send(level="5").get_json()["success"])
        wait = self.client.post("/api/crowd/reports/999/wait",
                                data={"csrf_token": self.token(), "wait_minutes": "5"})
        self.assertEqual(wait.get_json()["message"], "找不到這筆回報")

    def test_new_browser_counts_as_new_device(self):
        # 新的 test_client = 新的 cookie = 新的裝置（跟開無痕視窗一樣）
        self.assertTrue(self.send(level="2").get_json()["success"])
        self.client = food_app.app.test_client()
        self.assertTrue(self.send(level="2").get_json()["success"])

    def test_label_needs_two_devices(self):
        # 1 個裝置回報：還是「尚無即時回報」
        self.send(level="3", wait_minutes="10")
        html = self.client.get("/shop/2").get_data(as_text=True)
        self.assertIn("尚無即時回報", html)
        self.assertNotIn("crowd-tag crowd-high", html)   # 介面改版：👥 換成線條圖示，改比對「人多」標籤的 class
        # 第 2 個裝置（新瀏覽器）回報後，重新整理就出現標籤（送出時會清掉這間店的快取，不用等 1 分鐘）
        self.client = food_app.app.test_client()
        self.send(level="3", wait_minutes="20")
        html = self.client.get("/shop/2").get_data(as_text=True)
        self.assertIn("crowd-tag crowd-high", html)
        self.assertIn("排隊約 15 分鐘", html)
        self.assertIn("2 人回報 · 最近一筆 不到 1 分鐘前", html)
        # 店家卡片（/info）也看得到同一個標籤
        self.assertIn("crowd-tag crowd-high", self.client.get("/info?all=1").get_data(as_text=True))

    def test_page_still_works_when_labels_fail(self):
        with patch("report_service.crowd_labels", side_effect=RuntimeError("資料庫壞了")):
            response = self.client.get("/shop/2")
        self.assertEqual(response.status_code, 200)
        self.assertIn("現在人多嗎？", response.get_data(as_text=True))   # 按鈕還在，只是沒有標籤


if __name__ == "__main__":
    unittest.main()
