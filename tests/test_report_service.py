"""report_store.py、report_service.py（回報的資料層與邏輯）的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_report_service -v

每個測試用一個全新的暫存資料庫，不會碰到真正的 data/reports.db。
"""
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 讓 tests/ 裡 import 得到專案的檔案
import report_service  # noqa: E402
import report_store  # noqa: E402

PASSED_TIME = time.time() - 60   # 一分鐘前打開的表單（超過最短填表時間）


def ctx(device="裝置A", user_id=None):
    return {"device_id": device, "user_id": user_id, "page_url": "/info", "user_agent": "test"}


def form(**fields):
    """一份「真人填的」表單：有合法的 form_token、honeypot 空白。"""
    data = {"form_token": report_service.make_form_token(PASSED_TIME), "website": ""}
    data.update(fields)
    return data


class ReportStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REPORTS_DB_PATH"] = str(Path(self.tmp.name) / "reports.db")

    def tearDown(self):
        del os.environ["REPORTS_DB_PATH"]
        self.tmp.cleanup()

    def test_init_creates_table(self):
        report_store.init_db()
        self.assertEqual(report_store.pending_count(), 0)

    def test_add_and_list(self):
        report_store.add_report("bug", "按鈕按了沒反應啦", "h1", field="功能壞掉")
        rows = report_store.list_reports()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "pending")
        self.assertRegex(rows[0]["created_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")   # UTC 文字

    def test_database_rejects_unknown_kind(self):
        with self.assertRaises(sqlite3.IntegrityError):
            report_store.add_report("spam", "內容", "h1")

    def test_update_status_sets_handled_at(self):
        rid = report_store.add_report("bug", "描述描述描述描述", "h1")
        self.assertTrue(report_store.update_status(rid, "accepted", "已修"))
        row = report_store.list_reports()[0]
        self.assertEqual((row["status"], row["admin_note"]), ("accepted", "已修"))
        self.assertTrue(row["handled_at"])
        report_store.update_status(rid, "pending", None)
        self.assertIsNone(report_store.list_reports()[0]["handled_at"])
        self.assertFalse(report_store.update_status(999, "accepted", None))

    def test_export_and_backup(self):
        report_store.add_report("bug", "描述描述描述描述", "h1")
        rid = report_store.add_report("bug", "已處理的那筆", "h1")
        report_store.update_status(rid, "rejected", None)
        out = Path(self.tmp.name) / "pending.csv"
        self.assertEqual(report_store.export_pending_csv(out), 1)   # 只匯出 pending
        self.assertNotIn("device_hash", out.read_text(encoding="utf-8-sig"))
        self.assertTrue(report_store.backup(Path(self.tmp.name) / "backups").exists())


class ReportServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REPORTS_DB_PATH"] = str(Path(self.tmp.name) / "reports.db")

    def tearDown(self):
        del os.environ["REPORTS_DB_PATH"]
        self.tmp.cleanup()

    def test_device_hash_is_not_raw_id(self):
        h = report_service.device_hash("abc")
        self.assertNotIn("abc", h)
        self.assertEqual(h, report_service.device_hash("abc"))   # 同一個代碼 → 同一個雜湊
        self.assertNotEqual(h, report_service.device_hash("abd"))

    def test_bug_report_saved_with_hash(self):
        ok, _ = report_service.submit_bug(form(bug_type="功能壞掉", description="骰子頁按了按鈕沒有任何反應"), ctx())
        self.assertTrue(ok)
        row = report_store.list_reports()[0]
        self.assertEqual((row["kind"], row["field"]), ("bug", "功能壞掉"))
        self.assertEqual(row["device_hash"], report_service.device_hash("裝置A"))

    def test_bug_description_length(self):
        ok, message = report_service.submit_bug(form(bug_type="其他", description="太短"), ctx())
        self.assertFalse(ok)
        self.assertIn("10～500", message)

    def test_honeypot_and_too_fast_are_silently_dropped(self):
        filled = form(bug_type="其他", description="這是一段夠長的描述", website="http://spam")
        self.assertTrue(report_service.submit_bug(filled, ctx())[0])   # 假裝成功
        too_fast = dict(form(bug_type="其他", description="這是一段夠長的描述"),
                        form_token=report_service.make_form_token())   # 剛剛才打開
        self.assertTrue(report_service.submit_bug(too_fast, ctx())[0])
        forged = dict(form(bug_type="其他", description="這是一段夠長的描述"), form_token="100.abc")
        self.assertTrue(report_service.submit_bug(forged, ctx())[0])
        self.assertEqual(report_store.list_reports(), [])               # 其實一筆都沒存

    def test_hourly_limit(self):
        for i in range(report_service.HOURLY_LIMIT):
            ok, _ = report_service.submit_bug(form(bug_type="其他", description=f"第 {i} 個問題的描述"), ctx())
            self.assertTrue(ok)
        ok, message = report_service.submit_bug(form(bug_type="其他", description="第六個問題的詳細描述內容"), ctx())
        self.assertFalse(ok)
        self.assertIn("這一小時", message)
        # 換一台裝置就不受影響
        self.assertTrue(report_service.submit_bug(form(bug_type="其他", description="別台裝置送出的問題描述"),
                                                  ctx("裝置B"))[0])

    def test_hourly_limit_follows_logged_in_user(self):
        """登入的人換了裝置代碼（例如重新登入），還是算同一個人。"""
        for i in range(report_service.HOURLY_LIMIT):
            report_service.submit_bug(form(bug_type="其他", description=f"第 {i} 個問題的描述"), ctx(f"d{i}", 7))
        self.assertFalse(report_service.submit_bug(form(bug_type="其他", description="再一個問題的詳細描述內容"),
                                                   ctx("新代碼", 7))[0])

    def test_same_shop_field_once_per_day(self):
        self.assertTrue(report_service.submit_shop_fix(1, form(field="價位", suggestion="漲到 120 了"), ctx())[0])
        ok, message = report_service.submit_shop_fix(1, form(field="價位", suggestion="真的漲了"), ctx())
        self.assertFalse(ok)
        self.assertIn("24 小時", message)
        # 同一間店的其他欄位可以
        self.assertTrue(report_service.submit_shop_fix(1, form(field="標籤", suggestion="應該是麵類"), ctx())[0])

    def test_shop_fix_field_must_be_in_list(self):
        self.assertFalse(report_service.submit_shop_fix(1, form(field="亂填", suggestion="內容內容"), ctx())[0])

    def test_new_shop_merges_fields(self):
        ok, _ = report_service.submit_new_shop(form(shop_name="新麵店", place="光復路"), ctx())
        self.assertTrue(ok)
        row = report_store.list_reports()[0]
        self.assertIsNone(row["shop_id"])
        self.assertIn("店名：新麵店", row["suggestion"])

    def test_closed_from_review_dedup(self):
        self.assertTrue(report_service.report_closed_from_review(3, ctx()))
        self.assertFalse(report_service.report_closed_from_review(3, ctx()))   # 24 小時內不重複寫
        self.assertEqual(len(report_store.list_reports()), 1)

    def test_page_url_only_keeps_site_paths(self):
        self.assertEqual(report_service.clean_page_url("/info?q=麵"), "/info?q=麵")
        self.assertIsNone(report_service.clean_page_url("https://evil.example"))
        self.assertIsNone(report_service.clean_page_url("//evil.example"))

    def test_multi_report_goes_first(self):
        report_service.submit_shop_fix(2, form(field="價位", suggestion="一個人回報"), ctx("x"))
        for d in ("a", "b", "c"):
            report_service.submit_shop_fix(1, form(field="營業時間", suggestion="一～五 11:00-20:00"), ctx(d))
        report_service.submit_shop_fix(2, form(field="標籤", suggestion="最新的一筆"), ctx("y"))
        shops = pd.DataFrame({"shop_id": [1, 2], "name": ["甲店", "乙店"], "hours": ["11:00-14:00", None],
                              "closed_days": ["日", None], "price_min": [80, None], "price_max": [None, None],
                              "tags": ["麵類", None], "address": [None, None], "area": [None, None],
                              "building": [None, None], "note": [None, None]})
        rows = report_service.admin_reports(shops=shops)
        self.assertEqual([r["multi"] for r in rows], [True, True, True, False, False])
        self.assertEqual(rows[0]["shop_name"], "甲店")
        self.assertEqual(rows[0]["current"], "11:00-14:00（公休：週日）")

    def test_is_admin(self):
        os.environ["ADMIN_USERNAMES"] = "Alice, bob"
        try:
            self.assertTrue(report_service.is_admin({"username": "alice"}))
            self.assertFalse(report_service.is_admin({"username": "carol"}))
            self.assertFalse(report_service.is_admin(None))
        finally:
            del os.environ["ADMIN_USERNAMES"]


if __name__ == "__main__":
    unittest.main()
