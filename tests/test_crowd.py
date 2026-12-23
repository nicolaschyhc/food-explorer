"""人潮回報（階段 2、3）的自動測試：report_store 的 crowd_* 函式、report_service 的規則、即時標籤和時段統計圖。

執行（在專案根目錄）：
    python -m unittest tests.test_crowd -v

每個測試用一個全新的暫存資料庫，不會碰到真正的 data/reports.db。
時間都用固定的 NOW 傳進函式，所以不管什麼時候跑，結果都一樣。
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 讓 tests/ 裡 import 得到專案的檔案
import report_service  # noqa: E402
import report_store  # noqa: E402
from time_utils import TAIPEI, now_utc, utc_text  # noqa: E402

# 2026-12-22（週二）UTC 04:00 = 台北 12:00，午餐時間
NOW = datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc)


def ago(minutes):
    """NOW 的幾分鐘前。"""
    return NOW - timedelta(minutes=minutes)


def shop(shop_id=1, hours="11:00-14:00", closed_days=None):
    """一間假店家（跟試算表讀進來的一列一樣是 pandas 的 Series）。"""
    return pd.Series({"shop_id": shop_id, "name": f"測試店{shop_id}", "hours": hours, "closed_days": closed_days})


def ctx(device="裝置A", user_id=None):
    return {"device_id": device, "user_id": user_id, "page_url": "/info", "user_agent": "test"}


def row(level, minutes_ago, device, wait=None):
    """crowd_summary 吃的一筆回報（跟 report_store.crowd_since 回傳的格式一樣）。"""
    return {"level": level, "wait_minutes": wait, "created_at": utc_text(ago(minutes_ago)),
            "device_hash": device}


class TempDbTest(unittest.TestCase):
    """每個測試都換一個新的暫存資料庫，並清掉人潮標籤的快取。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REPORTS_DB_PATH"] = str(Path(self.tmp.name) / "reports.db")
        os.environ.pop("CROWD_SKIP_OPEN_CHECK", None)
        report_service.clear_crowd_cache()

    def tearDown(self):
        del os.environ["REPORTS_DB_PATH"]
        os.environ.pop("CROWD_SKIP_OPEN_CHECK", None)
        report_service.clear_crowd_cache()
        self.tmp.cleanup()


# ------------------------------------------------------------------
# 儲存層
# ------------------------------------------------------------------
class CrowdStoreTest(TempDbTest):
    def test_add_and_get(self):
        report_id = report_store.add_crowd(3, 2, "h1", wait_minutes=10)
        r = report_store.get_crowd(report_id)
        self.assertEqual((r["shop_id"], r["level"], r["wait_minutes"]), (3, 2, 10))
        self.assertRegex(r["created_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")   # UTC 文字
        self.assertIsNone(report_store.get_crowd(999))

    def test_database_rejects_bad_values(self):
        # 資料庫的 CHECK 是最後一道防線：就算 report_service 漏擋，也存不進去
        for level, wait in [(0, None), (4, None), (2, -1), (2, 121)]:
            with self.assertRaises(sqlite3.IntegrityError):
                report_store.add_crowd(1, level, "h1", wait_minutes=wait)

    def test_crowd_since_filters_shop_and_time(self):
        report_store.add_crowd(1, 1, "h1", created_at=utc_text(ago(10)))
        report_store.add_crowd(2, 3, "h2", created_at=utc_text(ago(10)))
        report_store.add_crowd(3, 2, "h3", created_at=utc_text(ago(10)))   # 不在要查的店裡
        report_store.add_crowd(1, 2, "h4", created_at=utc_text(ago(60)))   # 太舊
        rows = report_store.crowd_since([1, 2], utc_text(ago(45)))
        self.assertEqual(sorted(r["shop_id"] for r in rows), [1, 2])
        self.assertEqual(report_store.crowd_since([], utc_text(ago(45))), [])

    def test_set_wait_only_once(self):
        report_id = report_store.add_crowd(1, 2, "h1")
        self.assertTrue(report_store.set_crowd_wait(report_id, 15))
        self.assertFalse(report_store.set_crowd_wait(report_id, 30))
        self.assertEqual(report_store.get_crowd(report_id)["wait_minutes"], 15)

    def test_delete_between_and_by_prefix(self):
        report_store.add_crowd(1, 3, "h1", created_at=utc_text(ago(30)))
        report_store.add_crowd(1, 3, "h2", created_at=utc_text(ago(10)))
        report_store.add_crowd(2, 3, "h3", created_at=utc_text(ago(10)))
        report_store.add_crowd(2, 1, "demo-1", created_at=utc_text(ago(5)))
        start, end = utc_text(ago(20)), utc_text(NOW)
        self.assertEqual(report_store.count_crowd_between(1, start, end), 1)
        self.assertEqual(report_store.delete_crowd_between(1, start, end), 1)
        self.assertEqual(report_store.delete_crowd_by_prefix("demo-"), 1)
        left = report_store.crowd_since([1, 2], utc_text(ago(60)))
        self.assertEqual(sorted(r["device_hash"] for r in left), ["h1", "h3"])


# ------------------------------------------------------------------
# 送出規則
# ------------------------------------------------------------------
class SubmitCrowdTest(TempDbTest):
    def test_success(self):
        ok, message, report_id = report_service.submit_crowd(shop(), {"level": "3"}, ctx(), now=NOW)
        self.assertTrue(ok, message)
        self.assertEqual(message, "感謝回報！")
        saved = report_store.get_crowd(report_id)
        self.assertEqual(saved["level"], 3)
        self.assertNotEqual(saved["device_hash"], "裝置A")   # 只存雜湊，不存原始代碼

    def test_rejects_bad_level_and_wait(self):
        for form in [{"level": "4"}, {"level": "0"}, {"level": "abc"}, {},
                     {"level": "2", "wait_minutes": "121"}, {"level": "2", "wait_minutes": "-1"},
                     {"level": "2", "wait_minutes": "5.5"}]:
            ok, _, report_id = report_service.submit_crowd(shop(), form, ctx(), now=NOW)
            self.assertFalse(ok, form)
            self.assertIsNone(report_id)
        ok, _, _ = report_service.submit_crowd(shop(), {"level": "2", "wait_minutes": ""}, ctx(), now=NOW)
        self.assertTrue(ok)   # 排隊分鐘不填也可以

    def test_same_shop_within_20_minutes_blocked(self):
        self.assertTrue(report_service.submit_crowd(shop(), {"level": "1"}, ctx(), now=ago(19))[0])
        ok, message, _ = report_service.submit_crowd(shop(), {"level": "2"}, ctx(), now=NOW)
        self.assertFalse(ok)
        self.assertIn("20 分鐘", message)
        # 別的裝置、別間店不受影響
        self.assertTrue(report_service.submit_crowd(shop(), {"level": "2"}, ctx("裝置B"), now=NOW)[0])
        self.assertTrue(report_service.submit_crowd(shop(2), {"level": "2"}, ctx(), now=NOW)[0])

    def test_same_shop_after_20_minutes_ok(self):
        self.assertTrue(report_service.submit_crowd(shop(), {"level": "1"}, ctx(), now=ago(21))[0])
        self.assertTrue(report_service.submit_crowd(shop(), {"level": "2"}, ctx(), now=NOW)[0])

    def test_logged_in_user_blocked_on_other_device(self):
        report_service.submit_crowd(shop(), {"level": "1"}, ctx("手機", user_id=7), now=NOW)
        ok, _, _ = report_service.submit_crowd(shop(), {"level": "1"}, ctx("電腦", user_id=7), now=NOW)
        self.assertFalse(ok)

    def test_hourly_limit(self):
        for i in range(report_service.CROWD_HOURLY_LIMIT):
            self.assertTrue(report_service.submit_crowd(shop(100 + i), {"level": "2"}, ctx(), now=NOW)[0])
        ok, message, _ = report_service.submit_crowd(shop(999), {"level": "2"}, ctx(), now=NOW)
        self.assertFalse(ok)
        self.assertIn("一小時", message)

    def test_closed_shop_rejected(self):
        # 台北 15:00（UTC 07:00）不在 11:00-14:00 裡
        closed_time = datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc)
        ok, message, _ = report_service.submit_crowd(shop(), {"level": "2"}, ctx(), now=closed_time)
        self.assertFalse(ok)
        self.assertEqual(message, "這間店目前沒營業")
        # 公休日（週二）也算沒營業
        ok, message, _ = report_service.submit_crowd(shop(closed_days="二"), {"level": "2"}, ctx(), now=NOW)
        self.assertEqual(message, "這間店目前沒營業")

    def test_unknown_hours_accepted(self):
        # 試算表沒填營業時間（is_open_now 回傳 None）：無法判斷，照收
        ok, _, _ = report_service.submit_crowd(shop(hours=None), {"level": "2"}, ctx(), now=NOW)
        self.assertTrue(ok)

    def test_skip_open_check_setting(self):
        os.environ["CROWD_SKIP_OPEN_CHECK"] = "1"
        closed_time = datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc)
        ok, _, _ = report_service.submit_crowd(shop(), {"level": "2"}, ctx(), now=closed_time)
        self.assertTrue(ok)


class SubmitWaitTest(TempDbTest):
    def setUp(self):
        super().setUp()
        _, _, self.report_id = report_service.submit_crowd(shop(), {"level": "3"}, ctx(), now=NOW)

    def test_fill_once(self):
        ok, _ = report_service.submit_crowd_wait(self.report_id, {"wait_minutes": "15"}, ctx(), now=NOW)
        self.assertTrue(ok)
        self.assertEqual(report_store.get_crowd(self.report_id)["wait_minutes"], 15)
        ok, message = report_service.submit_crowd_wait(self.report_id, {"wait_minutes": "20"}, ctx(), now=NOW)
        self.assertFalse(ok)
        self.assertIn("填過", message)

    def test_bad_value(self):
        for value in ["", "121", "abc"]:
            ok, _ = report_service.submit_crowd_wait(self.report_id, {"wait_minutes": value}, ctx(), now=NOW)
            self.assertFalse(ok, value)

    def test_other_device_cannot_fill(self):
        ok, message = report_service.submit_crowd_wait(self.report_id, {"wait_minutes": "5"}, ctx("裝置B"), now=NOW)
        self.assertFalse(ok)
        self.assertEqual(message, "找不到這筆回報")

    def test_too_late(self):
        later = NOW + timedelta(minutes=21)
        ok, _ = report_service.submit_crowd_wait(self.report_id, {"wait_minutes": "5"}, ctx(), now=later)
        self.assertFalse(ok)


# ------------------------------------------------------------------
# 即時標籤計算（純計算，不用資料庫）
# ------------------------------------------------------------------
class CrowdSummaryTest(unittest.TestCase):
    def summary(self, rows):
        return report_service.crowd_summary(rows, now=NOW)

    def test_no_reports(self):
        s = self.summary([])
        self.assertEqual((s["status"], s["text"], s["devices"]), ("none", "尚無即時回報", 0))

    def test_one_device_not_enough(self):
        # 同一個裝置送很多筆，還是只算 1 人
        s = self.summary([row(3, 1, "A"), row(3, 25, "A")])
        self.assertEqual(s["text"], "尚無即時回報")
        self.assertEqual(s["devices"], 1)
        self.assertIsNone(s["meta"])

    def test_two_devices_show_label(self):
        s = self.summary([row(2, 3, "A"), row(2, 8, "B")])
        self.assertEqual((s["status"], s["text"]), ("normal", "普通"))
        self.assertEqual(s["meta"], "2 人回報 · 最近一筆 3 分鐘前")

    def test_thresholds(self):
        # 同一時間的回報權重一樣，加權平均 = 一般平均
        self.assertEqual(self.summary([row(1, 0, "A"), row(2, 0, "B")])["text"], "人少")   # 1.5
        self.assertEqual(self.summary([row(2, 0, "A"), row(2, 0, "B")])["text"], "普通")   # 2.0
        self.assertEqual(self.summary([row(2, 0, "A"), row(3, 0, "B")])["text"], "人多")   # 2.5

    def test_newer_reports_weigh_more(self):
        # A 剛剛說「擠」（權重 1），B 30 分鐘前說「空」（權重 0.25）
        # 加權平均 = (3×1 + 1×0.25) ÷ (1 + 0.25) = 2.6 → 人多
        s = self.summary([row(3, 0, "A"), row(1, 30, "B")])
        self.assertEqual(s["average"], 2.6)
        self.assertEqual(s["text"], "人多")
        # 反過來：(1×1 + 3×0.25) ÷ 1.25 = 1.4 → 人少
        s = self.summary([row(1, 0, "A"), row(3, 30, "B")])
        self.assertEqual(s["average"], 1.4)
        self.assertEqual(s["text"], "人少")

    def test_half_life_weight(self):
        # 15 分鐘前的權重剛好是一半：(3×1 + 1×0.5) ÷ 1.5 = 2.333…
        # average 只顯示到小數第 2 位（2.33），但比門檻時用的是沒四捨五入的 2.333…，比 2.33 大 → 人多
        s = self.summary([row(3, 0, "A"), row(1, 15, "B")])
        self.assertEqual(s["average"], 2.33)
        self.assertEqual(s["text"], "人多")

    def test_older_than_45_minutes_ignored(self):
        s = self.summary([row(3, 5, "A"), row(3, 46, "B")])
        self.assertEqual(s["text"], "尚無即時回報")
        self.assertEqual(s["devices"], 1)

    def test_wait_median(self):
        self.assertIsNone(self.summary([row(2, 0, "A", wait=10), row(2, 0, "B")])["wait_minutes"])
        self.assertEqual(self.summary([row(2, 0, "A", wait=5), row(2, 0, "B", wait=10)])["wait_minutes"], 8)
        self.assertEqual(self.summary([row(2, 0, "A", wait=5), row(2, 0, "B", wait=10),
                                       row(2, 0, "C", wait=120)])["wait_minutes"], 10)

    def test_latest_just_now(self):
        s = self.summary([row(2, 0, "A"), row(2, 10, "B")])
        self.assertEqual(s["meta"], "2 人回報 · 最近一筆 不到 1 分鐘前")


# ------------------------------------------------------------------
# 一次查很多間店 + 快取
# ------------------------------------------------------------------
class CrowdLabelsTest(TempDbTest):
    def add(self, shop_id, level, minutes_ago, device):
        report_store.add_crowd(shop_id, level, device,
                               created_at=utc_text(now_utc() - timedelta(minutes=minutes_ago)))

    def test_one_query_for_many_shops(self):
        self.add(1, 3, 2, "A")
        self.add(1, 3, 5, "B")
        self.add(2, 1, 2, "A")
        with mock.patch.object(report_store, "crowd_since", wraps=report_store.crowd_since) as spy:
            labels = report_service.crowd_labels([1, 2, 3])
            self.assertEqual(spy.call_count, 1)        # 三間店只查一次
            report_service.crowd_labels([1, 2, 3])
            self.assertEqual(spy.call_count, 1)        # 第二次全部用快取
        self.assertEqual(labels[1]["text"], "人多")
        self.assertEqual(labels[2]["text"], "尚無即時回報")
        self.assertEqual(labels[3]["devices"], 0)

    def test_new_report_clears_cache(self):
        os.environ["CROWD_SKIP_OPEN_CHECK"] = "1"
        self.add(1, 1, 2, "A")
        self.assertEqual(report_service.crowd_labels([1])[1]["text"], "尚無即時回報")
        ok, _, _ = report_service.submit_crowd(shop(), {"level": "1"}, ctx("裝置B"))
        self.assertTrue(ok)
        self.assertEqual(report_service.crowd_labels([1])[1]["text"], "人少")   # 不用等 1 分鐘



# ------------------------------------------------------------------
# 時段統計圖（階段 3）
# ------------------------------------------------------------------
def taipei_at(day, hour, minute=0, level=2):
    """一筆「台北時間 2026-12-<day> hour:minute」的回報（存的時候轉成 UTC，跟真的資料一樣）。
    日期對照：12/19 週六、12/20 週日、12/21 週一、12/22 週二（NOW 那天）。"""
    when = datetime(2026, 12, day, hour, minute, tzinfo=TAIPEI)
    return {"level": level, "created_at": utc_text(when), "device_hash": "x", "wait_minutes": None}


class CrowdChartTest(unittest.TestCase):
    def test_grid_uses_taipei_time(self):
        reports = [taipei_at(21, 12, level=1), taipei_at(21, 12, 30, level=3), taipei_at(21, 12, 50, level=3),
                   taipei_at(19, 12),                    # 週六 → 週末
                   taipei_at(21, 7, 30)]                 # 台北週一 07:30 = UTC 週日 23:30，要算在「平日 7 點」
        grid = report_service.crowd_hourly_grid(reports)
        self.assertEqual(grid["weekday"][12], {"count": 3, "median": 3})
        self.assertEqual(grid["weekend"][12]["count"], 1)
        self.assertEqual(grid["weekday"][7]["count"], 1)
        self.assertEqual(grid["total"], 5)

    def test_even_count_median(self):
        grid = report_service.crowd_hourly_grid([taipei_at(21, 12, level=1), taipei_at(21, 12, level=2)])
        self.assertEqual(grid["weekday"][12]["median"], 1.5)

    def test_chart_hours(self):
        self.assertEqual(report_service.chart_hours(shop(hours="11:30-14:00"), False), [11, 12, 13])
        self.assertEqual(report_service.chart_hours(shop(hours="11:00-14:30"), False), [11, 12, 13, 14])
        self.assertEqual(report_service.chart_hours(shop(hours="22:00-02:00"), False), [22, 23, 0, 1])
        self.assertEqual(report_service.chart_hours(shop(closed_days="六,日"), True), [])   # 週末全休
        self.assertIsNone(report_service.chart_hours(shop(hours=None), False))           # 沒填營業時間

    def test_chart_bars_threshold_and_now(self):
        reports = [taipei_at(21, 12, level=3)] * 3 + [taipei_at(21, 11, level=1)] * 2
        chart = report_service.crowd_chart(shop(hours="11:00-14:00"),
                                           report_service.crowd_hourly_grid(reports), NOW)
        self.assertTrue(chart["enough"])
        self.assertEqual(chart["default_tab"], "weekday")       # NOW 是週二
        weekday, weekend = chart["tabs"]
        bars = {b["hour"]: b for b in weekday["bars"]}
        self.assertEqual(list(bars), [11, 12, 13])
        self.assertEqual((bars[12]["percent"], bars[12]["text"]), (100, "人多"))
        self.assertTrue(bars[12]["now"])                        # NOW = 台北 12:00
        self.assertFalse(bars[11]["enough"])                    # 只有 2 筆，不到 3 筆
        self.assertIsNone(bars[11]["percent"])
        self.assertFalse(any(b["now"] for b in weekend["bars"]))   # 今天不是週末，週末分頁不標現在

    def test_not_enough_anywhere(self):
        chart = report_service.crowd_chart(shop(), report_service.crowd_hourly_grid([taipei_at(21, 12)] * 2), NOW)
        self.assertFalse(chart["enough"])


class CrowdStatsTest(TempDbTest):
    def setUp(self):
        super().setUp()
        report_service.clear_stats_cache()

    def tearDown(self):
        report_service.clear_stats_cache()
        super().tearDown()

    def test_last_28_days_and_cache(self):
        report_store.add_crowd(1, 3, "A", created_at=utc_text(NOW - timedelta(days=3)))
        report_store.add_crowd(1, 3, "B", created_at=utc_text(NOW - timedelta(days=30)))   # 超過 28 天，不算
        with mock.patch.object(report_store, "crowd_since", wraps=report_store.crowd_since) as spy:
            self.assertEqual(report_service.crowd_hourly_stats(1, NOW)["total"], 1)
            report_service.crowd_hourly_stats(1, NOW)
            self.assertEqual(spy.call_count, 1)   # 第二次用快取，不再查資料庫


if __name__ == "__main__":
    unittest.main()
