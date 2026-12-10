"""recommend.py（加權推薦、轉盤）的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_recommend -v
"""
import random
import sys
import unittest
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import recommend  # noqa: E402

# 三家測試用的店：A 很近、B 在 1000 公尺外、C 沒座標也沒價格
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


class FactorTest(unittest.TestCase):
    def test_budget_score(self):
        self.assertEqual(recommend.budget_score(80, 120, 150), 1.0)    # 全部在預算內
        self.assertEqual(recommend.budget_score(200, 300, 150), 0.0)   # 最低價就超過
        self.assertAlmostEqual(recommend.budget_score(120, 200, 150), 0.375)   # (150-120)/(200-120)
        self.assertEqual(recommend.budget_score(None, None, 150), recommend.UNKNOWN_SCORE)
        self.assertEqual(recommend.budget_score(150, 200, 150), 0.5)   # 最低價剛好等於預算 → 0.5
        self.assertEqual(recommend.budget_score(150, 150, 150), 1.0)   # 只有一個價格且等於預算 → 全部在預算內
        self.assertAlmostEqual(recommend.budget_score(140, 200, 150), 10 / 60)   # 一般情況照公式
        self.assertEqual(recommend.budget_score(100, None, 150), 1.0)  # 只有「100 元起」
        self.assertEqual(recommend.budget_score(400, 500, None), 1.0)  # 不限預算：有價格就滿分
        self.assertEqual(recommend.budget_score(None, None, None), recommend.UNKNOWN_SCORE)

    def test_distance_score(self):
        self.assertEqual(recommend.distance_score(0, 1000), 1.0)
        self.assertAlmostEqual(recommend.distance_score(250, 1000), 0.75)
        self.assertEqual(recommend.distance_score(3000, 1000), 0.0)     # 比最遠還遠 → 0，不會變負的
        self.assertIsNone(recommend.distance_score(None, 1000))

    def test_bayes_average(self):
        self.assertEqual(recommend.bayes_average(0, 0, 4.0), 4.0)       # 沒評論 = 全站平均
        self.assertAlmostEqual(recommend.bayes_average(10, 2, 4.0), 4.4)   # (3×4 + 10) / 5
        many = recommend.bayes_average(5 * 100, 100, 4.0)
        self.assertGreater(many, 4.9)                                     # 評論很多 → 接近自己的平均

    def test_max_distance_uses_farthest_pair(self):
        d = recommend.max_distance_m(SHOPS)
        self.assertAlmostEqual(d, 1000, delta=10)    # 緯度差 0.009 度 ≈ 1000 公尺
        one_point = SHOPS.iloc[:1]
        self.assertEqual(recommend.max_distance_m(one_point), recommend.FALLBACK_MAX_DISTANCE_M)


class ScoreTest(unittest.TestCase):
    def test_scores_with_position(self):
        scored = recommend.score_shops(SHOPS, REVIEWS, "balanced", 150, position=(24.7900, 120.9900))
        a = scored[scored["name"] == "A"].iloc[0]
        # 距離分 1、評價：全站平均 4，(3×4+10)/5=4.4 → 0.85、預算分 1
        expected = 100 * (0.40 * 1 + 0.35 * 0.85 + 0.25 * 1)
        self.assertAlmostEqual(a["rec_score"], round(expected, 1))
        self.assertEqual(scored["name"].tolist()[0], "A")              # A 最高分，排第一
        c = scored[scored["name"] == "C"].iloc[0]
        self.assertEqual(c["distance_score"], recommend.UNKNOWN_SCORE)  # 沒座標 → 一半
        self.assertEqual(c["review_count"], 0)
        self.assertAlmostEqual(c["avg_rating"], 4.0)                   # 沒評論 → 全站平均

    def test_without_position_distance_is_ignored(self):
        scored = recommend.score_shops(SHOPS, REVIEWS, "hurry", 150, position=None)
        a = scored[scored["name"] == "A"].iloc[0]
        # 趕時間：評價 0.20、預算 0.15 → 放大成 0.20/0.35、0.15/0.35
        expected = 100 * (0.20 / 0.35 * 0.85 + 0.15 / 0.35 * 1)
        self.assertAlmostEqual(a["rec_score"], round(expected, 1))

    def test_modes_change_the_ranking(self):
        far_cheap_good = pd.DataFrame({
            "shop_id": [1, 2], "name": ["近但貴又普通", "遠但便宜又好吃"],
            "price_min": [140, 60], "price_max": [300, 90],
            "lat": [24.7900, 24.7990], "lon": [120.99, 120.99],
        })
        reviews = pd.DataFrame({"shop_id": [1] * 5 + [2] * 5, "score": [3] * 5 + [5] * 5})
        pos = (24.7900, 120.9900)
        hurry = recommend.score_shops(far_cheap_good, reviews, "hurry", 150, pos)
        save = recommend.score_shops(far_cheap_good, reviews, "save", 150, pos)
        self.assertEqual(hurry["name"].iloc[0], "近但貴又普通")
        self.assertEqual(save["name"].iloc[0], "遠但便宜又好吃")


class WheelTest(unittest.TestCase):
    def make_scored(self, n):
        return pd.DataFrame({"name": [f"店{i}" for i in range(n)],
                             "rec_score": [100 - i * 10 for i in range(n)]})

    def test_wheel_takes_top_eight(self):
        wheel, winner = recommend.pick_wheel(self.make_scored(12), random.Random(1))
        self.assertEqual(len(wheel), 8)
        self.assertEqual(wheel["name"].tolist(), [f"店{i}" for i in range(8)])
        self.assertIn(winner, range(8))

    def test_fewer_than_eight_shops(self):
        wheel, _ = recommend.pick_wheel(self.make_scored(3), random.Random(1))
        self.assertEqual(len(wheel), 3)

    def test_winner_frequency_follows_score_squared(self):
        """抽 20000 次，每家被抽中的比例要接近「推薦分² ÷ 推薦分²總和」。
        分數 60、30、10 → 平方 3600、900、100 → 機率 78.3%、19.6%、2.2%"""
        scored = pd.DataFrame({"name": ["高", "中", "低"], "rec_score": [60.0, 30.0, 10.0]})
        rng = random.Random(42)
        counts = Counter(recommend.pick_wheel(scored, rng)[1] for _ in range(20000))
        for index, expected in enumerate([3600 / 4600, 900 / 4600, 100 / 4600]):
            self.assertAlmostEqual(counts[index] / 20000, expected, delta=0.015)

    def test_weights_are_squared_scores(self):
        scored = pd.DataFrame({"name": ["好", "普通", "零分"], "rec_score": [90.0, 60.0, 0.0]})
        # 零分的店推薦分當作 MIN_WHEEL_WEIGHT（1），平方還是 1：機率很小但不是 0
        self.assertEqual(recommend.wheel_weights(scored), [8100.0, 3600.0, 1.0])


if __name__ == "__main__":
    unittest.main()
