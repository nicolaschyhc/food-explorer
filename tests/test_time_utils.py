"""time_utils.py（時區工具）和「營業中」判斷的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_time_utils -v

重點：這裡都用「固定的 UTC 時間」來測，模擬 PythonAnywhere 伺服器（時區是 UTC）的情況，
不管你的電腦設定在哪個時區，測試結果都一樣。
"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 讓 tests/ 裡 import 得到專案的檔案
import time_utils  # noqa: E402
from utils import is_open_now  # noqa: E402

# UTC 2026-12-18（週五）16:30 = 台北 2026-12-19（週六）00:30
FRIDAY_NIGHT_UTC = datetime(2026, 12, 18, 16, 30, tzinfo=timezone.utc)
# UTC 2026-12-14（週一）04:00 = 台北 2026-12-14（週一）12:00
MONDAY_NOON_TAIPEI_IN_UTC = datetime(2026, 12, 14, 4, 0, tzinfo=timezone.utc)


class TimeUtilsTest(unittest.TestCase):
    def test_now_utc_has_utc_timezone(self):
        self.assertEqual(time_utils.now_utc().utcoffset().total_seconds(), 0)

    def test_now_taipei_is_utc_plus_8(self):
        self.assertEqual(time_utils.now_taipei().utcoffset().total_seconds(), 8 * 3600)

    def test_to_taipei_crosses_midnight(self):
        t = time_utils.to_taipei(FRIDAY_NIGHT_UTC)
        self.assertEqual((t.year, t.month, t.day, t.hour, t.minute), (2026, 12, 19, 0, 30))

    def test_to_taipei_treats_naive_as_utc(self):
        t = time_utils.to_taipei(datetime(2026, 12, 14, 4, 0))
        self.assertEqual(t.hour, 12)

    def test_time_info_weekend(self):
        info = time_utils.taipei_time_info(FRIDAY_NIGHT_UTC)
        self.assertEqual(info, {"hour": 0, "minute": 30, "weekday": 5,
                                "weekday_char": "六", "is_weekend": True})

    def test_time_info_weekday(self):
        info = time_utils.taipei_time_info(MONDAY_NOON_TAIPEI_IN_UTC)
        self.assertEqual((info["hour"], info["weekday_char"], info["is_weekend"]), (12, "一", False))


class IsOpenNowTest(unittest.TestCase):
    """營業中判斷：就算傳進去的是 UTC 時間，也要用台北時間判斷。"""

    def test_lunch_shop_open_at_taipei_noon(self):
        shop = {"hours": "11:00-14:00", "closed_days": None}
        # UTC 04:00 如果直接拿來比，會以為是早上 4 點 → 休息中；正確答案是台北 12:00 → 營業中
        self.assertIs(is_open_now(shop, MONDAY_NOON_TAIPEI_IN_UTC), True)

    def test_closed_day_uses_taipei_weekday(self):
        # UTC 還是週五，台北已經是週六；週六公休的店要顯示休息中
        shop = {"hours": "00:00-23:59", "closed_days": "六"}
        self.assertIs(is_open_now(shop, FRIDAY_NIGHT_UTC), False)

    def test_late_night_shop(self):
        shop = {"hours": "18:00-02:00", "closed_days": None}
        self.assertIs(is_open_now(shop, FRIDAY_NIGHT_UTC), True)   # 台北 00:30，跨午夜的時段內


if __name__ == "__main__":
    unittest.main()
