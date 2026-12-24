"""recommend.py（加權推薦：伺服器這邊的計算）的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_recommend -v

距離符合度、加總、排名、轉盤抽籤在瀏覽器（static/recommend.js 的 FoodRec），不在這裡測。
"""
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import recommend  # noqa: E402

# 三家測試用的店：A 便宜有評論、B 稍貴評論差、C 沒座標也沒價格
SHOPS = pd.DataFrame({
    "shop_id": [1, 2, 3],
    "name": ["A", "B", "C"],
    "price_min": [80, 120, None],
    "price_max": [120, 200, None],
    "lat": [24.7900, 24.7990, None],
    "lon": [120.9900, 120.9900, None],
    "area": [None] * 3, "building": [None] * 3, "address": [None] * 3,
})
REVIEWS = pd.DataFrame({"shop_id": [1, 1, 2], "score": [5, 5, 2],
                        "nickname": ["x"] * 3, "comment": ["y"] * 3, "time": ["t"] * 3})


class ModeTest(unittest.TestCase):
    def test_weights_add_up_to_one(self):
        for key, mode in recommend.MODES.items():
            total = mode["distance"] + mode["rating"] + mode["budget"]
            self.assertAlmostEqual(total, 1.0, msg=key)

    def test_unknown_mode_falls_back_to_balanced(self):
        self.assertEqual(recommend.get_mode("亂打")[0], "balanced")
        self.assertEqual(recommend.weights_of("<script>"), {"distance": 0.40, "rating": 0.35, "budget": 0.25})


class FactorTest(unittest.TestCase):
    def test_budget_score(self):
        self.assertEqual(recommend.budget_score(80, 120, 150), 1.0)    # 全部在預算內
        self.assertEqual(recommend.budget_score(200, 300, 150), 0.0)   # 最低價就超過
        self.assertAlmostEqual(recommend.budget_score(120, 200, 150), 0.375)   # (150-120)/(200-120)
        self.assertEqual(recommend.budget_score(None, None, 150), recommend.UNKNOWN_SCORE)
        self.assertEqual(recommend.budget_score(150, 200, 150), 0.5)   # 最低價剛好等於預算 → 0.5
        self.assertEqual(recommend.budget_score(150, 150, 150), 1.0)   # 只有一個價格且等於預算
        self.assertAlmostEqual(recommend.budget_score(140, 200, 150), 10 / 60)
        self.assertEqual(recommend.budget_score(100, None, 150), 1.0)  # 只有「100 元起」
        self.assertEqual(recommend.budget_score(400, 500, None), 1.0)  # 不限預算：有價格就滿分
        self.assertEqual(recommend.budget_score(None, None, None), recommend.UNKNOWN_SCORE)

    def test_shop_average(self):
        self.assertIsNone(recommend.shop_average(0, 0, 4.0))            # 沒評論 → 不計評價
        self.assertAlmostEqual(recommend.shop_average(5, 1, 4.0), 4.25)   # 1 則：貝氏 (3×4 + 5) / 4
        self.assertAlmostEqual(recommend.shop_average(10, 2, 4.0), 4.4)   # 2 則：貝氏 (3×4 + 10) / 5
        self.assertAlmostEqual(recommend.shop_average(15, 3, 4.0), 5.0)   # 3 則以上：直接平均 15 / 3
        self.assertAlmostEqual(recommend.shop_average(8, 4, 4.0), 2.0)

    def test_bayes_average(self):
        self.assertEqual(recommend.bayes_average(0, 0, 4.0), 4.0)       # 沒評論 = 全站平均
        self.assertAlmostEqual(recommend.bayes_average(10, 2, 4.0), 4.4)   # (3×4 + 10) / 5
        self.assertGreater(recommend.bayes_average(5 * 100, 100, 4.0), 4.9)   # 評論很多 → 接近自己的平均

    def test_rating_score(self):
        self.assertEqual(recommend.rating_score(1), 0)
        self.assertEqual(recommend.rating_score(3), 0.5)
        self.assertEqual(recommend.rating_score(5), 1)
        self.assertIsNone(recommend.rating_score(None))                  # 沒評論 → 不計評價


class ScoreTest(unittest.TestCase):
    def test_partial_scores_keep_order(self):
        scored = recommend.partial_scores(SHOPS, REVIEWS, 150)
        self.assertEqual(scored["name"].tolist(), ["A", "B", "C"])     # 順序不變（排名在瀏覽器做）
        a, c = scored.iloc[0], scored.iloc[2]
        self.assertAlmostEqual(a["avg_rating"], 4.4)                    # 全站平均 4，(3×4+10)/5
        self.assertAlmostEqual(a["rating_score"], 0.85)
        self.assertEqual(a["budget_score"], 1.0)
        self.assertEqual(c["review_count"], 0)
        self.assertTrue(pd.isna(c["avg_rating"]))                       # 沒評論 → 空值（不計評價）
        self.assertTrue(pd.isna(c["rating_score"]))
        self.assertEqual(c["budget_score"], recommend.UNKNOWN_SCORE)

    def test_score_without_distance(self):
        # 趕時間：評價 0.20、預算 0.15 → 放大成 0.20/0.35、0.15/0.35
        expected = 100 * (0.20 / 0.35 * 0.85 + 0.15 / 0.35 * 1)
        self.assertAlmostEqual(recommend.score_without_distance(0.85, 1.0, "hurry"), round(expected, 1))

    def test_score_without_distance_no_reviews(self):
        # 沒位置、也沒評論 → 只剩預算，分數就是預算符合度 × 100
        self.assertEqual(recommend.score_without_distance(None, 0.5, "balanced"), 50.0)

    def test_candidates_contain_no_user_data(self):
        scored = recommend.partial_scores(SHOPS, REVIEWS, 150)
        cands = recommend.candidates(scored)
        self.assertEqual(set(cands[0]), {"id", "name", "lat", "lng", "rating", "budget"})
        self.assertEqual(cands[0]["lat"], 24.79)
        self.assertIsNone(cands[2]["lat"])                              # 沒座標 → None（JSON 的 null）
        self.assertIsNone(cands[2]["rating"])                           # 沒評論 → null，瀏覽器不計評價

    def test_rec_view_starts_without_distance(self):
        scored = recommend.partial_scores(SHOPS, REVIEWS, None)
        view = recommend.rec_view(scored.iloc[0], "quality", None)
        labels = [b["label"] for b in view["bars"]]
        self.assertEqual(labels, ["距離符合度", "評價符合度", "預算符合度"])
        self.assertFalse(view["bars"][0]["active"])                     # 距離一開始是灰的
        self.assertIn("預算不限", view["bars"][2]["text"])
        self.assertEqual(view["data"]["wd"], 0.20)                      # 權重放在 data 給 JS 用
        self.assertEqual(view["score"], round(recommend.score_without_distance(0.85, 1.0, "quality")))
        # 沒評論的店：評價量尺是灰的，data 裡的 rating 是 None（模板就不放 data-rating）
        empty = recommend.rec_view(scored.iloc[2], "quality", None)
        self.assertFalse(empty["bars"][1]["active"])
        self.assertIsNone(empty["data"]["rating"])
        self.assertEqual(empty["score"], round(100 * recommend.UNKNOWN_SCORE))
        no_text = str(view["bars"])
        self.assertNotIn("權重", no_text)                               # 畫面文字不顯示權重


if __name__ == "__main__":
    unittest.main()
