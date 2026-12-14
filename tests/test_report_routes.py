"""回報相關網址（/report/...、/review 的「今天有營業嗎」、/admin/reports）的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_report_routes -v

用暫存的 reports.db、reviews.db，店家資料換成固定的兩間店，不會碰到真正的資料，也不用連網路。
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 讓 tests/ 裡 import 得到專案的檔案
import app as food_app  # noqa: E402
import report_service  # noqa: E402
import report_store  # noqa: E402
import review_service  # noqa: E402

FAKE_SHOPS = pd.DataFrame({
    "shop_id": [1, 2], "name": ["測試便當", "測試麵店"], "tags": ["便當", "麵類"],
    "hours": ["11:00-14:00", None], "closed_days": [None, None], "price_min": [80, None],
    "price_max": [120, None], "address": [None, None], "area": ["小吃部", None],
    "building": [None, None], "note": [None, None], "place_id": [None, None],
    "lat": [None, None], "lon": [None, None],
})


class ReportRoutesBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REPORTS_DB_PATH"] = str(Path(self.tmp.name) / "reports.db")
        os.environ["REVIEWS_DB_PATH"] = str(Path(self.tmp.name) / "reviews.db")
        self.patches = [
            patch("app.load_restaurants", return_value=FAKE_SHOPS.copy()),
            patch("review_service.load_restaurants", return_value=FAKE_SHOPS.copy()),
        ]
        for p in self.patches:
            p.start()
        review_service._recent.clear()
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        del os.environ["REPORTS_DB_PATH"], os.environ["REVIEWS_DB_PATH"]
        self.tmp.cleanup()

    def token(self, path="/report/bug"):
        """打開一個頁面，拿到 session 裡的 csrf_token。"""
        self.client.get(path)
        with self.client.session_transaction() as s:
            return s["_csrf_token"]

    def human(self, **fields):
        """模擬真人：一分鐘前打開表單、honeypot 沒填。"""
        data = {"csrf_token": self.token(), "website": "",
                "form_token": report_service.make_form_token(time.time() - 60)}
        data.update(fields)
        return data


class ReportFormTest(ReportRoutesBase):
    def test_pages_render(self):
        for path in ("/report/bug?page=/info", "/report/shop/1", "/report/new-shop"):
            html = self.client.get(path).get_data(as_text=True)
            self.assertIn('name="csrf_token"', html, path)
            self.assertIn("不會記錄你的位置和 IP", html, path)
        self.assertEqual(self.client.get("/report/shop/999").status_code, 404)

    def test_footer_link_carries_page(self):
        html = self.client.get("/review").get_data(as_text=True)
        self.assertIn("/report/bug?page=/review", html)

    def test_bug_report_success(self):
        r = self.client.post("/report/bug", data=self.human(
            bug_type="畫面跑版", description="手機上店家卡片的按鈕疊在一起", page_url="/info"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["Location"], "/info")
        row = report_store.list_reports()[0]
        self.assertEqual((row["kind"], row["page_url"]), ("bug", "/info"))
        self.assertTrue(row["user_agent"])

    def test_missing_csrf_rejected(self):
        data = self.human(bug_type="其他", description="這是一段夠長的描述內容")
        del data["csrf_token"]
        r = self.client.post("/report/bug", data=data)
        self.assertEqual(r.status_code, 400)
        self.assertIn("表單已過期", r.get_data(as_text=True))
        self.assertEqual(report_store.list_reports(), [])

    def test_shop_fix_and_rate_limit_message(self):
        ok = self.client.post("/report/shop/1", data=self.human(field="價位", suggestion="漲到 100 元了"))
        self.assertEqual(ok.status_code, 302)
        again = self.client.post("/report/shop/1", data=self.human(field="價位", suggestion="真的漲了"))
        self.assertEqual(again.status_code, 400)
        self.assertIn("24 小時內已經回報過", again.get_data(as_text=True))

    def test_hourly_limit_shows_message(self):
        for i in range(report_service.HOURLY_LIMIT):
            self.client.post("/report/new-shop", data=self.human(shop_name=f"新店{i}", place="光復路"))
        r = self.client.post("/report/new-shop", data=self.human(shop_name="第六間", place="光復路"))
        self.assertIn("這一小時已經送出", r.get_data(as_text=True))
        self.assertEqual(len(report_store.list_reports()), report_service.HOURLY_LIMIT)

    def test_honeypot_silently_dropped(self):
        r = self.client.post("/report/new-shop", data=self.human(shop_name="廣告", place="x", website="spam"))
        self.assertEqual(r.status_code, 302)   # 看起來成功
        self.assertEqual(report_store.list_reports(), [])

    def test_review_closed_today_creates_report(self):
        data = {"csrf_token": self.token("/review"), "shop_id": "1", "nickname": "小明",
                "score": "4", "comment": "今天去沒開", "open_today": "no"}
        self.assertEqual(self.client.post("/review", data=data).status_code, 302)
        rows = report_store.list_reports()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["kind"], rows[0]["shop_id"], rows[0]["field"]), ("shop_fix", 1, "營業時間"))
        self.assertIn("今天沒營業", rows[0]["suggestion"])

    def test_review_open_today_yes_creates_nothing(self):
        data = {"csrf_token": self.token("/review"), "shop_id": "1", "nickname": "小明",
                "score": "4", "comment": "好吃", "open_today": "yes"}
        self.client.post("/review", data=data)
        self.assertEqual(report_store.list_reports(), [])


class AdminReportsTest(ReportRoutesBase):
    def setUp(self):
        super().setUp()
        import auth_service
        self.auth_db = str(Path(self.tmp.name) / "users.sqlite3")
        self.auth_patch = patch("app.config.auth_database_path", return_value=self.auth_db)
        self.auth_patch.start()
        auth_service.init_db(self.auth_db)
        auth_service.register_user(self.auth_db, "boss", "組長", "safePass123")
        auth_service.register_user(self.auth_db, "member", "組員", "safePass123")
        os.environ["ADMIN_USERNAMES"] = "Boss"   # 大小寫不同也算

    def tearDown(self):
        self.auth_patch.stop()
        del os.environ["ADMIN_USERNAMES"]
        super().tearDown()

    def login(self, username):
        token = self.token("/login")
        self.client.post("/login", data={"csrf_token": token, "username": username, "password": "safePass123"})

    def add(self, device, shop_id=1, field="價位", suggestion="漲價了"):
        return report_store.add_report("shop_fix", suggestion, device, shop_id=shop_id, field=field)

    def test_not_logged_in_gets_404(self):
        self.assertEqual(self.client.get("/admin/reports").status_code, 404)

    def test_non_admin_gets_404(self):
        self.login("member")
        self.assertEqual(self.client.get("/admin/reports").status_code, 404)
        rid = self.add("d1")
        r = self.client.post(f"/admin/reports/{rid}", data={"csrf_token": self.token("/"), "new_status": "accepted"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(report_store.list_reports()[0]["status"], "pending")

    def test_admin_sees_pending_with_multi_first(self):
        self.add("solo", shop_id=2, field="標籤", suggestion="一個人說的")
        for d in ("a", "b", "c"):
            self.add(d, suggestion=f"{d} 說漲到 100")
        self.add("newest", shop_id=2, field="價位", suggestion="最新的一筆")
        self.login("boss")
        html = self.client.get("/admin/reports").get_data(as_text=True)
        self.assertIn("待處理 5 筆", html)
        self.assertIn("多人回報", html)
        self.assertLess(html.index("c 說漲到 100"), html.index("最新的一筆"))   # 多人回報排前面
        self.assertIn("80–120 元", html)        # 試算表目前的值
        self.assertIn("回報後台", html)          # 管理員頁尾有後台連結

    def test_admin_filter_and_update(self):
        rid = self.add("d1")
        report_store.add_report("bug", "按鈕沒有反應的詳細描述", "d2", field="功能壞掉")
        self.login("boss")
        html = self.client.get("/admin/reports?kind=bug").get_data(as_text=True)
        self.assertIn("按鈕沒有反應", html)
        self.assertNotIn("漲價了", html)

        # 沒有 CSRF：不改
        self.client.post(f"/admin/reports/{rid}", data={"new_status": "accepted"})
        self.assertEqual(report_store.list_reports(kind="shop_fix")[0]["status"], "pending")

        r = self.client.post(f"/admin/reports/{rid}?status=pending", data={
            "csrf_token": self.token("/admin/reports"), "new_status": "accepted", "admin_note": "已改試算表"})
        self.assertEqual(r.status_code, 302)
        row = report_store.list_reports(kind="shop_fix")[0]
        self.assertEqual((row["status"], row["admin_note"]), ("accepted", "已改試算表"))
        self.assertTrue(row["handled_at"])
        # 預設只看 pending，處理過的就不見了；選「全部狀態」看得到
        self.assertNotIn("漲價了", self.client.get("/admin/reports").get_data(as_text=True))
        self.assertIn("漲價了", self.client.get("/admin/reports?status=all").get_data(as_text=True))

    def test_user_text_is_escaped(self):
        report_store.add_report("bug", "<script>alert(1)</script> 這段要被轉義", "d1", field="其他")
        self.login("boss")
        html = self.client.get("/admin/reports").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)


if __name__ == "__main__":
    unittest.main()
