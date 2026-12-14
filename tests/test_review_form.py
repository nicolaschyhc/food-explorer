"""/review 評論表單的自動測試：CSRF 驗證、評分驗證、正常送出。

執行（在專案根目錄）：
    python -m unittest tests.test_review_form -v

新觀念：
- test_client() 是 Flask 內建的「假瀏覽器」，不用真的開伺服器就能送請求、看回應。
- patch 可以暫時把某個函式換成假的：這裡把「讀店家資料」換成固定的兩間店，
  測試就不用連到 Google 試算表。
評論資料庫一樣指到暫存資料夾，不會碰到真正的 data/reviews.db。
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
import review_service  # noqa: E402
import review_store  # noqa: E402

FAKE_SHOPS = pd.DataFrame({"shop_id": [1, 2], "name": ["測試便當", "測試麵店"]})


class ReviewFormTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REVIEWS_DB_PATH"] = str(Path(self.tmp.name) / "test.db")
        # app.py 和 review_service.py 各自 import 了 load_restaurants，兩個都要換
        self.patches = [
            patch("app.load_restaurants", return_value=FAKE_SHOPS.copy()),
            patch("review_service.load_restaurants", return_value=FAKE_SHOPS.copy()),
        ]
        for p in self.patches:
            p.start()
        review_service._recent.clear()   # 清掉防洗版的紀錄，避免測試之間互相影響
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        del os.environ["REVIEWS_DB_PATH"]
        self.tmp.cleanup()

    def _token(self):
        """先打開 /review 頁面，拿到 session 裡的 csrf_token。"""
        self.client.get("/review")
        with self.client.session_transaction() as s:
            return s["_csrf_token"]

    def _post(self, **fields):
        data = {"shop_id": "1", "nickname": "小明", "score": "5", "comment": "好吃"}
        data.update(fields)
        return self.client.post("/review", data=data)

    def test_form_contains_csrf_field(self):
        html = self.client.get("/review").get_data(as_text=True)
        self.assertIn('name="csrf_token"', html)

    def test_missing_csrf_is_rejected(self):
        response = self._post()   # 沒有 csrf_token
        self.assertEqual(response.status_code, 400)
        self.assertIn("表單已過期", response.get_data(as_text=True))
        self.assertTrue(review_store.load_reviews().empty)   # 沒有寫進資料庫

    def test_wrong_csrf_is_rejected(self):
        self._token()
        response = self._post(csrf_token="偽造的值")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(review_store.load_reviews().empty)

    def test_invalid_score_shows_error(self):
        token = self._token()
        for bad in ["abc", "", "4.5", "0", "9"]:
            response = self._post(csrf_token=token, score=bad)
            self.assertIn("評分必須是 1~5 的整數", response.get_data(as_text=True), bad)
        self.assertTrue(review_store.load_reviews().empty)   # 一則都沒存，更不會變成 4 顆星

    def test_valid_review_is_saved(self):
        token = self._token()
        response = self._post(csrf_token=token, score="3")
        self.assertEqual(response.status_code, 302)          # 成功會 redirect 回評論頁
        reviews = review_store.load_reviews()
        self.assertEqual(len(reviews), 1)
        self.assertEqual(int(reviews.iloc[0]["score"]), 3)


if __name__ == "__main__":
    unittest.main()
