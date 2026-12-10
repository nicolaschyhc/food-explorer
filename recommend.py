"""加權推薦：用「距離、評價、預算」三個分數算出每家店的推薦分數（0～100），以及加權轉盤要用的 8 家店。

這個檔案只做計算，不碰畫面（沒有 HTML、沒有 Flask），所以可以直接用 Python 測試。

整體算法：
    距離分 = 1 − 距離 ÷ 最遠距離（最小 0）
    評價分 = (貝氏平均 − 1) ÷ 4
    預算分 = 價格範圍落在預算內的比例
    推薦分 = 100 × (距離權重 × 距離分 + 評價權重 × 評價分 + 預算權重 × 預算分)
三個分數都是 0～1，三個權重加起來 = 1，所以推薦分一定在 0～100 之間。
"""
import random
from itertools import combinations

import pandas as pd

from utils import distance_text, haversine_m, price_text

# ============ 可自行調整 ============
# 推薦模式：每個模式三個權重，加起來要等於 1
MODES = {
    "balanced": {"label": "平衡",     "distance": 0.40, "rating": 0.35, "budget": 0.25},
    "hurry":    {"label": "趕時間",   "distance": 0.65, "rating": 0.20, "budget": 0.15},
    "quality":  {"label": "想吃好的", "distance": 0.20, "rating": 0.60, "budget": 0.20},
    "save":     {"label": "月底省錢", "distance": 0.20, "rating": 0.20, "budget": 0.60},
}
DEFAULT_MODE = "balanced"
PRIOR_REVIEWS = 3           # 貝氏平均的 C：先假設每家店都有 3 則「全站平均分」的評論（跟 Hot 門檻一樣）
NO_REVIEW_SITE_AVG = 3.0    # 全站一則評論都沒有時，「全站平均」先當作 3 分（1～5 的中間）
UNKNOWN_SCORE = 0.5         # 價格未知、店家沒有座標時，那一項給一半分數（不獎勵也不懲罰）
BUDGET_EDGE_SCORE = 0.5     # 最低價剛好等於預算（買得起最便宜的品項）時的預算分
FALLBACK_MAX_DISTANCE_M = 1000   # 有座標的地點不到兩個時，最遠距離先用 1000 公尺
WHEEL_SIZE = 8              # 轉盤上放幾家店
MIN_WHEEL_WEIGHT = 1        # 推薦分 0 的店在轉盤上也留一點點位置（權重至少 1）
# ===================================

FACTORS = ("distance", "rating", "budget")   # 三個分數的固定順序（畫量尺時也照這個順序）
FACTOR_LABELS = {"distance": "距離符合度", "rating": "評價符合度", "budget": "預算符合度"}   # 量尺上顯示的名稱


def get_mode(name):
    """把網址或表單傳來的模式名稱轉成 (模式代號, 權重字典)；不認得的名稱一律用「平衡」。"""
    key = name if name in MODES else DEFAULT_MODE
    return key, MODES[key]


def mode_options():
    """給模板畫「模式」按鈕用：[(代號, 名稱, 權重字典), ...]"""
    return [(key, m["label"], m) for key, m in MODES.items()]


# ------------------------------------------------------------------
# 三個分數各自的算法
# ------------------------------------------------------------------
def max_distance_m(shops):
    """所有店家裡，相距最遠的兩家店之間的距離（公尺），當作距離分的「滿分距離」。

    新觀念：combinations(清單, 2) 會列出「所有兩兩一組」的組合，例如 [A, B, C] → (A,B)、(A,C)、(B,C)。
    同一棟樓的店座標一樣，先用 set 去掉重複的座標，要算的組合會少很多。
    """
    lat = pd.to_numeric(shops["lat"], errors="coerce")
    lon = pd.to_numeric(shops["lon"], errors="coerce")
    points = {(a, b) for a, b in zip(lat, lon) if pd.notna(a) and pd.notna(b)}
    if len(points) < 2:
        return FALLBACK_MAX_DISTANCE_M
    farthest = max(haversine_m(p[0], p[1], q[0], q[1]) for p, q in combinations(points, 2))
    return farthest if farthest > 0 else FALLBACK_MAX_DISTANCE_M


def distance_score(meters, max_distance):
    """越近越高分：0 公尺 = 1 分，最遠距離（或更遠）= 0 分，中間按比例。沒有距離回傳 None。"""
    if meters is None or pd.isna(meters):
        return None
    return max(0.0, 1 - meters / max_distance)


def rating_table(reviews):
    """回傳 (全站平均分, {店家代號: (分數總和, 評論則數)})。"""
    if reviews.empty:
        return NO_REVIEW_SITE_AVG, {}
    scores = pd.to_numeric(reviews["score"], errors="coerce")
    data = pd.DataFrame({"shop_id": reviews["shop_id"], "score": scores}).dropna()
    if data.empty:
        return NO_REVIEW_SITE_AVG, {}
    grouped = data.groupby("shop_id")["score"].agg(["sum", "count"])
    table = {int(sid): (float(row["sum"]), int(row["count"])) for sid, row in grouped.iterrows()}
    return float(data["score"].mean()), table


def bayes_average(total, count, site_avg):
    """貝氏平均：評論越少，越接近全站平均；評論越多，越接近這家店自己的平均。
    沒有評論（count = 0）時，結果剛好就是全站平均。"""
    return (PRIOR_REVIEWS * site_avg + total) / (PRIOR_REVIEWS + count)


def rating_score(avg):
    """把 1～5 分換成 0～1：1 分 → 0、3 分 → 0.5、5 分 → 1。"""
    return (avg - 1) / 4


def budget_score(price_min, price_max, budget):
    """價格範圍有多少落在預算內（0～1）。

    - 最低價就超過預算 → 0
    - 最高價也在預算內 → 1
    - 最低價剛好等於預算 → BUDGET_EDGE_SCORE（0.5）
      （照下一行的公式會是 0，但其實買得起最便宜的品項，所以 12/03 改成給一半）
    - 預算卡在中間 → (預算 − 最低價) ÷ (最高價 − 最低價)
    - 沒填價格 → UNKNOWN_SCORE
    - 只填最低價（例如「100 元起」）→ 把最高價當成跟最低價一樣
    - budget 是 None（使用者沒設預算上限，例如店家資訊頁的滑桿拉到最右邊）→ 有填價格就是 1
    """
    low = pd.to_numeric(price_min, errors="coerce")
    high = pd.to_numeric(price_max, errors="coerce")
    if pd.isna(low):
        return UNKNOWN_SCORE
    if budget is None:
        return 1.0
    if pd.isna(high) or high < low:
        high = low
    if low > budget:
        return 0.0
    if high <= budget:
        return 1.0
    if low == budget:
        return BUDGET_EDGE_SCORE
    return (budget - low) / (high - low)


# ------------------------------------------------------------------
# 合起來：替每家店算推薦分數
# ------------------------------------------------------------------
def score_shops(shops, reviews, mode, budget, position=None, max_distance=None):
    """回傳一份新的店家表格，多出這些欄位，並依推薦分由高到低排序：
        distance_m（公尺）、distance_score、avg_rating（貝氏平均）、review_count、
        rating_score、budget_score、rec_score（0～100）

    shops：要評分的店家（已經篩選過類別、預算、營業中）
    reviews：全部評論（review_store.load_reviews() 的結果）
    mode：模式代號，例如 "hurry"
    budget：使用者的預算上限（元）；None = 不限預算
    position：使用者位置 (緯度, 經度)；沒有就是 None，這時不計距離，另外兩項權重按比例放大
    max_distance：最遠距離（公尺），應該用「全部店家」算（max_distance_m），不是只用篩選後的店
    """
    _, weights = get_mode(mode)
    max_distance = max_distance or max_distance_m(shops)
    site_avg, table = rating_table(reviews)
    df = shops.copy()

    # ---- 距離 ----
    if position is None:
        df["distance_m"] = float("nan")
        df["distance_score"] = None
    else:
        lat = pd.to_numeric(df["lat"], errors="coerce")
        lon = pd.to_numeric(df["lon"], errors="coerce")
        df["distance_m"] = [
            haversine_m(position[0], position[1], a, b) if pd.notna(a) and pd.notna(b) else float("nan")
            for a, b in zip(lat, lon)
        ]
        # 有位置、但這家店沒填座標 → 給 UNKNOWN_SCORE
        df["distance_score"] = [
            UNKNOWN_SCORE if pd.isna(d) else distance_score(d, max_distance) for d in df["distance_m"]
        ]

    # ---- 評價 ----
    stats = [table.get(int(sid), (0.0, 0)) for sid in df["shop_id"]]
    df["review_count"] = [count for _, count in stats]
    df["avg_rating"] = [bayes_average(total, count, site_avg) for total, count in stats]
    df["rating_score"] = df["avg_rating"].map(rating_score)

    # ---- 預算 ----
    df["budget_score"] = [budget_score(lo, hi, budget) for lo, hi in zip(df["price_min"], df["price_max"])]

    # ---- 加權加總 ----
    # 沒有位置：只用評價、預算兩項，權重除以兩者的和，讓它們加起來還是 1
    used = [f for f in FACTORS if not (f == "distance" and position is None)]
    weight_sum = sum(weights[f] for f in used)
    total = sum(df[f"{f}_score"].astype(float) * (weights[f] / weight_sum) for f in used)
    df["rec_score"] = (total * 100).round(1)
    # kind="stable"：分數一樣時維持原本的順序
    return df.sort_values("rec_score", ascending=False, kind="stable")


# ------------------------------------------------------------------
# 加權轉盤
# ------------------------------------------------------------------
def pick_wheel(scored, rng=random):
    """從評好分的店家（score_shops 的結果）挑出轉盤要用的店，並抽出結果。

    回傳 (轉盤上的店 DataFrame, 抽中的是第幾格)。
    - 轉盤放推薦分最高的 WHEEL_SIZE 家（不夠 8 家就全部放）
    - 每家被抽中的機率 = 自己的權重 ÷ 全部權重加總，權重是「推薦分的平方」（見 wheel_weights）
    - 轉盤上每一格的大小也照同樣的權重畫，所以「格子越大越容易中」，看到的就是真正的機率

    rng：亂數產生器。平常用 random 模組；測試時傳 random.Random(固定數字)，每次結果才會一樣。
    """
    wheel = scored.head(WHEEL_SIZE)
    weights = wheel_weights(wheel)
    # random.choices：照權重抽 k 個（這裡 k=1）。例如權重 [3, 1]，抽到第 0 個的機率是 3/4
    winner = rng.choices(range(len(wheel)), weights=weights, k=1)[0]
    return wheel, winner


def wheel_weights(wheel):
    """轉盤每一格的權重 = 推薦分的平方（推薦分最少當作 MIN_WHEEL_WEIGHT）。

    為什麼要平方：轉盤上的 8 家都是推薦分最高的店，分數很接近（例如 63～95 分），
    直接用分數當權重，機率只差 10%～16%，看起來幾乎平分。
    平方會把差距放大：90 分 vs 60 分，原本是 1.5 倍，平方後變成 8100 vs 3600 = 2.25 倍。
    """
    return [max(float(s), MIN_WHEEL_WEIGHT) ** 2 for s in wheel["rec_score"]]


# ------------------------------------------------------------------
# 給模板顯示用：把一家店的分數整理成「大字分數 + 三條量尺」
# ------------------------------------------------------------------
def rec_view(shop, mode, budget, has_position):
    """shop 是 score_shops 結果裡的一列。回傳模板（templates/_rec_score.html）要用的 dict。

    12/03：權重只在後台計算用，不顯示給使用者看，所以這裡不回傳權重。
    """
    key = get_mode(mode)[0]
    used = [f for f in FACTORS if has_position or f != "distance"]

    texts = {
        "distance": (distance_text(shop["distance_m"]) or "這家店還沒有座標")
                    if has_position else "沒有取得你的位置，這次不計距離",
        "rating": (f"{shop['avg_rating']:.1f} 分（{int(shop['review_count'])} 則評論）"
                   if shop["review_count"] else "還沒有評論"),
        "budget": f"{price_text(shop)}／" + ("預算不限" if budget is None else f"預算 {int(budget)} 元"),
    }
    bars = []
    for f in FACTORS:
        value = shop[f"{f}_score"]
        active = f in used and value is not None and not pd.isna(value)
        bars.append({
            "key": f,
            "label": FACTOR_LABELS[f],
            "percent": round(float(value) * 100) if active else 0,   # 量尺填滿幾 %
            "active": active,
            "text": texts[f],
        })
    return {"score": int(round(shop["rec_score"])), "mode_label": MODES[key]["label"], "bars": bars}
