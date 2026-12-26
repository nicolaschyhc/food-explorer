"""tools/check_shop_status.py 的測試。不連網路，不會用到 Google 額度。"""
import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check_shop_status as tool  # noqa: E402

# 試算表裡的一間店（座標在清大夜市附近）
SHOP = {"shop_id": 7, "name": "唐老鴨燒腊店", "area": "校外", "lat": 24.7980, "lon": 120.9961,
        "address": "新竹市東區建新路1號", "place_id": "PID7"}


def google_place(name="唐老鴨燒臘店", lat=24.7980, lon=120.9961, status="OPERATIONAL", pid="G1"):
    """假的 Google 回傳資料。"""
    return {"id": pid, "displayName": {"text": name},
            "location": {"latitude": lat, "longitude": lon}, "businessStatus": status}


class DistanceAndNameTest(unittest.TestCase):
    def test_distance_same_point_is_zero(self):
        self.assertEqual(tool.distance_m(24.79, 120.99, 24.79, 120.99), 0)

    def test_distance_about_111m_per_0001_degree_lat(self):
        self.assertAlmostEqual(tool.distance_m(24.79, 120.99, 24.791, 120.99), 111, delta=1)

    def test_names_match_one_char_different(self):
        self.assertTrue(tool.names_match("唐老鴨燒腊店", "唐老鴨燒臘店"))

    def test_names_match_contains(self):
        self.assertTrue(tool.names_match("金品", "金品魷魚羹臭豆腐"))

    def test_names_match_ignores_branch_in_brackets(self):
        self.assertTrue(tool.names_match("CoCo都可（東南街）", "COCO都可"))

    def test_names_do_not_match_different_shop(self):
        self.assertFalse(tool.names_match("懷香臭臭鍋", "懷念口味 大腸蚵仔麵線"))

    def test_names_empty_never_match(self):
        self.assertFalse(tool.names_match("", "任何店"))


class NeedsCheckTest(unittest.TestCase):
    def test_with_place_id_always_checked(self):
        self.assertTrue(tool.needs_check({"place_id": "X", "area": "清大校內"}))

    def test_campus_without_place_id_skipped_by_default(self):
        self.assertFalse(tool.needs_check({"place_id": float("nan"), "area": "清大校內"}))
        self.assertTrue(tool.needs_check({"place_id": float("nan"), "area": "清大校內"}, include_campus=True))

    def test_off_campus_without_place_id_checked(self):
        self.assertTrue(tool.needs_check({"place_id": "", "area": "校外"}))

    def test_shop_position_blank_is_none(self):
        self.assertIsNone(tool.shop_position({"lat": float("nan"), "lon": 120.99}))
        self.assertIsNone(tool.shop_position({}))


class ClassifyDetailsTest(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(tool.classify_details(google_place(), SHOP)["結果"], "正常")

    def test_closed_permanently(self):
        row = tool.classify_details(google_place(status="CLOSED_PERMANENTLY"), SHOP)
        self.assertEqual(row["結果"], "永久歇業")

    def test_closed_temporarily(self):
        row = tool.classify_details(google_place(status="CLOSED_TEMPORARILY"), SHOP)
        self.assertEqual(row["結果"], "暫時歇業")

    def test_moved_far_away(self):
        row = tool.classify_details(google_place(lat=24.83), SHOP)   # 往北約 3.5 公里
        self.assertEqual(row["結果"], "疑似搬家")
        self.assertGreater(row["距離_m"], tool.MOVED_DISTANCE_M)

    def test_just_under_threshold_is_normal(self):
        row = tool.classify_details(google_place(lat=24.7980 + 0.0025), SHOP)   # 約 278 公尺
        self.assertEqual(row["結果"], "正常")

    def test_invalid_place_id(self):
        self.assertEqual(tool.classify_details(None, SHOP)["結果"], "place_id 失效")

    def test_no_coordinates_cannot_be_moved(self):
        shop = dict(SHOP, lat=float("nan"), lon=float("nan"))
        row = tool.classify_details(google_place(lat=24.9), shop)
        self.assertEqual(row["結果"], "正常")
        self.assertEqual(row["距離_m"], "")


class ClassifySearchTest(unittest.TestCase):
    def test_found_nearby_gives_place_id(self):
        row = tool.classify_search(google_place(pid="NEW"), SHOP)
        self.assertEqual(row["結果"], "找到了")
        self.assertEqual(row["建議place_id"], "NEW")

    def test_nothing_found(self):
        self.assertEqual(tool.classify_search(None, SHOP)["結果"], "找不到")

    def test_different_shop_is_not_found(self):
        row = tool.classify_search(google_place(name="大桔燒肉"), SHOP)
        self.assertEqual(row["結果"], "找不到")
        self.assertEqual(row["建議place_id"], "")

    def test_same_name_far_away_is_moved(self):
        row = tool.classify_search(google_place(lat=24.84), SHOP)
        self.assertEqual(row["結果"], "疑似搬家")
        self.assertEqual(row["建議place_id"], "")

    def test_same_name_between_thresholds_needs_manual_check(self):
        row = tool.classify_search(google_place(lat=24.7980 + 0.002), SHOP)   # 約 222 公尺
        self.assertEqual(row["結果"], "找不到")

    def test_found_but_closed(self):
        row = tool.classify_search(google_place(status="CLOSED_PERMANENTLY"), SHOP)
        self.assertEqual(row["結果"], "永久歇業")


class ResumeFileTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "out.csv"

    def tearDown(self):
        self.temp_dir.cleanup()

    def _row(self, sid, result):
        return {"shop_id": sid, "name": "店", "結果": result, "原因": "", "距離_m": "", "建議place_id": ""}

    def test_missing_file_means_nothing_done(self):
        self.assertEqual(tool.load_done(self.path), set())

    def test_failed_rows_are_retried_and_removed(self):
        tool.append_row(self.path, self._row(1, "正常"))
        tool.append_row(self.path, self._row(2, tool.FAILED))
        tool.append_row(self.path, self._row(3, "永久歇業"))
        self.assertEqual(tool.load_done(self.path), {"1", "3"})
        tool.remove_failed_rows(self.path)
        with open(self.path, encoding="utf-8-sig", newline="") as f:
            ids = [r["shop_id"] for r in csv.DictReader(f)]
        self.assertEqual(ids, ["1", "3"])

    def test_header_written_once(self):
        tool.append_row(self.path, self._row(1, "正常"))
        tool.append_row(self.path, self._row(2, "正常"))
        with open(self.path, encoding="utf-8-sig") as f:
            self.assertEqual(f.read().count("shop_id"), 1)


class MainTest(unittest.TestCase):
    """用假的試算表和假的 Google 跑主程式，確認接續、--limit、取消都正常。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.out = Path(self.temp_dir.name) / "shop_status_check.csv"
        self.df = pd.DataFrame([
            dict(SHOP, shop_id=1, place_id="P1"),
            dict(SHOP, shop_id=2, place_id="P2"),
            dict(SHOP, shop_id=3, place_id=float("nan")),                     # 校外、沒 place_id → 用店名搜尋
            dict(SHOP, shop_id=4, place_id=float("nan"), area="清大校內"),   # 學餐 → 跳過
        ])
        self.calls = []
        self.patches = [
            patch.object(tool, "OUTPUT_FILE", self.out),
            patch.object(tool, "PAUSE_SECONDS", 0),
            patch.object(tool.config, "places_api_key", return_value="KEY"),
            patch.object(tool.utils, "load_restaurants", return_value=self.df),
            patch.object(tool.utils, "data_source", return_value="sheet"),
            patch.object(tool, "get_details", side_effect=self._fake_details),
            patch.object(tool, "search_by_name", side_effect=self._fake_search),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp_dir.cleanup()

    def _fake_details(self, pid, key):
        self.calls.append(pid)
        return google_place(status="CLOSED_PERMANENTLY" if pid == "P2" else "OPERATIONAL")

    def _fake_search(self, shop, key):
        self.calls.append("search")
        return google_place(pid="FOUND3")

    def _results(self):
        with open(self.out, encoding="utf-8-sig", newline="") as f:
            return {r["shop_id"]: r for r in csv.DictReader(f)}

    def test_full_run_skips_campus(self):
        self.assertEqual(tool.main(["--yes"]), 0)
        res = self._results()
        self.assertEqual(set(res), {"1", "2", "3"})
        self.assertEqual(res["2"]["結果"], "永久歇業")
        self.assertEqual(res["3"]["建議place_id"], "FOUND3")

    def test_limit_then_resume_does_not_repeat(self):
        tool.main(["--yes", "--limit", "1"])
        self.assertEqual(self.calls, ["P1"])
        tool.main(["--yes"])
        self.assertEqual(self.calls, ["P1", "P2", "search"])   # P1 沒有再查一次

    def test_failed_lookup_is_retried_next_time(self):
        with patch.object(tool, "get_details", side_effect=tool.LookupFailed("down")):
            tool.main(["--yes"])
        self.assertEqual(self._results()["1"]["結果"], tool.FAILED)
        tool.main(["--yes"])
        res = self._results()
        self.assertEqual(res["1"]["結果"], "正常")
        self.assertEqual(len(res), 3)

    def test_answer_no_makes_no_calls(self):
        with patch("builtins.input", return_value="n"):
            tool.main([])
        self.assertEqual(self.calls, [])
        self.assertFalse(self.out.exists())

    def test_not_sheet_source_stops(self):
        with patch.object(tool.utils, "data_source", return_value="local"):
            self.assertEqual(tool.main(["--yes"]), 1)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
