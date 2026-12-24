"""加權推薦：伺服器（Python）只算「不需要使用者位置」的部分。

推薦分數 = 100 × (距離權重 × 距離符合度 + 評價權重 × 評價符合度 + 預算權重 × 預算符合度)

分工（照 CLAUDE.md「使用者位置只能留在瀏覽器」的規則）：
- 這個檔案（伺服器）：評價符合度、預算符合度、四個模式的權重、給畫面用的資料
- static/recommend.js（瀏覽器的 window.FoodRec）：距離符合度、加總、排名、轉盤抽籤
  距離用 static/geo.js 的 window.FoodGeo 算，位置不會傳給伺服器。
  沒有取得位置時不計距離，評價和預算的權重按比例放大（score_without_distance 就是這個算法）。
- 評價：還沒有評論的店不計評價，評價權重照模式的比例分給距離和預算（跟「沒有位置就不計距離」同一個做法）；
  1～2 則評論用貝氏平均，3 則以上直接用這家店自己的平均分（見 shop_average）。

這個檔案只做計算，不碰畫面（沒有 HTML），所以可以直接用 Python 測試。
給畫面用的文字（模式名稱、量尺說明）用 i18n.t() 翻譯；不在網頁請求裡（例如跑測試）時 t() 回傳中文。
"""
import pandas as pd

from i18n import t
from utils import price_text

# ============ 可自行調整 ============
# 推薦模式：每個模式三個權重，加起來要等於 1（權重只在計算用，畫面上不顯示）
MODES = {
    "balanced": {"label": "平衡",     "distance": 0.40, "rating": 0.35, "budget": 0.25},
    "hurry":    {"label": "趕時間",   "distance": 0.65, "rating": 0.20, "budget": 0.15},
    "quality":  {"label": "想吃好的", "distance": 0.20, "rating": 0.60, "budget": 0.20},
    "save":     {"label": "月底省錢", "distance": 0.20, "rating": 0.20, "budget": 0.60},
}
DEFAULT_MODE = "balanced"
PRIOR_REVIEWS = 3           # 貝氏平均的 C：先假設每家店都有 3 則「全站平均分」的評論（跟 Hot 門檻一樣）
BAYES_MAX_REVIEWS = 3       # 評論少於 3 則（1～2 則）才用貝氏平均；3 則以上直接用這家店自己的平均分
NO_REVIEW_SITE_AVG = 3.0    # 全站一則評論都沒有時，「全站平均」先當作 3 分（1～5 的中間）
UNKNOWN_SCORE = 0.5         # 價格未知時給一半分數（不獎勵也不懲罰）；店家沒座標時，static/recommend.js 也用 0.5
BUDGET_EDGE_SCORE = 0.5     # 最低價剛好等於預算（買得起最便宜的品項）時的預算分
# 距離相關的數字（走路可接受的距離、轉盤放幾家、2.5 次方權重）在 static/recommend.js 上方
# ===================================

FACTORS = ("distance", "rating", "budget")   # 三個分數的固定順序（畫量尺時也照這個順序）
FACTOR_LABELS = {"distance": "距離符合度", "rating": "評價符合度", "budget": "預算符合度"}


def get_mode(name):
    """把網址傳來的模式名稱轉成 (模式代號, 權重字典)；不認得的名稱一律用「平衡」。"""
    key = name if name in MODES else DEFAULT_MODE
    return key, MODES[key]


def mode_options():
    """給模板畫「模式」按鈕用：[(代號, 名稱, 權重字典), ...]"""
    return [(key, t(m["label"]), m) for key, m in MODES.items()]


def weights_of(mode):
    """給瀏覽器用的三個權重：{"distance": 0.4, "rating": 0.35, "budget": 0.25}"""
    _, m = get_mode(mode)
    return {f: m[f] for f in FACTORS}


# ------------------------------------------------------------------
# 評價符合度
# ------------------------------------------------------------------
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


def shop_average(total, count, site_avg):
    """一家店在推薦裡用的平均分（1～5），或 None（不計評價）。

    - 0 則評論 → None：不計評價，評價的權重照比例分給距離和預算
    - 1～2 則（少於 BAYES_MAX_REVIEWS）→ 貝氏平均：評論太少，往全站平均拉，免得一則 5 分就衝第一
    - 3 則以上 → 直接平均（分數總和 ÷ 則數）
    """
    if count == 0:
        return None
    if count < BAYES_MAX_REVIEWS:
        return bayes_average(total, count, site_avg)
    return total / count


def rating_score(avg):
    """把 1～5 分換成 0～1：1 分 → 0、3 分 → 0.5、5 分 → 1。avg 是 None（沒有評論）時回傳 None。"""
    if avg is None or pd.isna(avg):
        return None
    return (avg - 1) / 4


# ------------------------------------------------------------------
# 預算符合度
# ------------------------------------------------------------------
def budget_score(price_min, price_max, budget):
    """價格範圍有多少落在預算內（0～1）。

    - 最低價就超過預算 → 0
    - 最高價也在預算內 → 1
    - 最低價剛好等於預算 → BUDGET_EDGE_SCORE（0.5）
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
# 合起來：替每家店算「不需要位置」的兩個分數
# ------------------------------------------------------------------
def partial_scores(shops, reviews, budget):
    """回傳一份新的店家表格，多出 review_count、avg_rating（shop_average 算的平均分）、rating_score、budget_score。
    沒有評論的店，avg_rating 和 rating_score 是空值（pandas 會存成 NaN），代表「不計評價」。
    順序跟傳進來的一樣（排名要等瀏覽器加上距離後才知道）。"""
    site_avg, table = rating_table(reviews)
    df = shops.copy()
    stats = [table.get(int(sid), (0.0, 0)) for sid in df["shop_id"]]
    df["review_count"] = [count for _, count in stats]
    df["avg_rating"] = [shop_average(total, count, site_avg) for total, count in stats]
    df["rating_score"] = [rating_score(avg) for avg in df["avg_rating"]]
    df["budget_score"] = [budget_score(lo, hi, budget) for lo, hi in zip(df["price_min"], df["price_max"])]
    return df


def score_without_distance(rating, budget, mode):
    """沒有使用者位置時的推薦分數（0～100）：只用評價和預算，權重除以「用到的權重總和」，加起來還是 1。
    rating 是 None（店家沒有評論）時也不計評價，只剩預算。
    static/recommend.js 的 FoodRec.score() 在沒有位置時算出來的會跟這裡一樣。"""
    w = weights_of(mode)
    parts = [(w["budget"], budget)]          # (權重, 分數) 的清單，只放「有算」的項目
    if rating is not None:
        parts.append((w["rating"], rating))
    weight_sum = sum(weight for weight, _ in parts)
    return round(100 * sum(weight * value for weight, value in parts) / weight_sum, 1)


def _optional(value):
    """空值（NaN、None）轉成 None，其他轉成 4 位小數；給 JSON 和模板用（None 在 JSON 裡是 null）。"""
    return None if value is None or pd.isna(value) else round(float(value), 4)


def _coord(value):
    """座標轉成數字；空白或打錯的回傳 None。"""
    number = pd.to_numeric(value, errors="coerce")
    return None if pd.isna(number) else float(number)


def candidates(scored):
    """給瀏覽器排名、抽轉盤用的店家清單（JSON 格式）。只有分數和店家座標，沒有使用者的任何資料。"""
    return [{
        "id": int(s["shop_id"]),
        "name": str(s["name"]),
        "lat": _coord(s.get("lat")),
        "lng": _coord(s.get("lon")),
        "rating": _optional(s["rating_score"]),    # 沒有評論 → None，瀏覽器就不計評價
        "budget": round(float(s["budget_score"]), 4),
    } for _, s in scored.iterrows()]


# ------------------------------------------------------------------
# 給模板顯示用：把一家店的分數整理成「大字分數 + 三條量尺」
# ------------------------------------------------------------------
def rec_view(shop, mode, budget):
    """shop 是 partial_scores 結果裡的一列。回傳模板（templates/_rec_score.html）要用的 dict。

    伺服器不知道使用者在哪，所以先用「不含距離」的分數畫出來；
    瀏覽器知道位置後，static/recommend.js 會用 data 裡的數字重算，填上距離量尺和新的分數。
    權重只放在 data 給程式用，畫面上不顯示。
    """
    key, _ = get_mode(mode)
    rating, budget_fit = _optional(shop["rating_score"]), float(shop["budget_score"])
    w = weights_of(mode)
    # 有數字的句子用 {佔位符}，t() 會把數字填進翻譯好的句子
    budget_text = t("預算不限") if budget is None else t("預算 {n} 元", n=int(budget))
    texts = {
        "distance": t("沒有取得你的位置，這次不計距離"),
        "rating": (t("{avg} 分（{n} 則評論）", avg=f"{shop['avg_rating']:.1f}", n=int(shop["review_count"]))
                   if rating is not None else t("還沒有評論，這次不計評價")),
        "budget": t("{price}／{budget}", price=price_text(shop), budget=budget_text),
    }
    values = {"distance": None, "rating": rating, "budget": budget_fit}
    bars = [{
        "key": f,
        "label": t(FACTOR_LABELS[f]),
        "percent": 0 if values[f] is None else round(values[f] * 100),   # 量尺填滿幾 %
        "active": values[f] is not None,                                  # 距離一開始是灰的；沒評論的評價一直是灰的
        "text": texts[f],
    } for f in FACTORS]
    return {
        "score": int(round(score_without_distance(rating, budget_fit, key))),
        "mode_label": t(MODES[key]["label"]),
        "bars": bars,
        # 給 static/recommend.js 重算用（模板放進 data-* 屬性）
        "data": {"rating": rating, "budget": round(budget_fit, 4),
                 "lat": _coord(shop.get("lat")), "lng": _coord(shop.get("lon")),
                 "wd": w["distance"], "wr": w["rating"], "wb": w["budget"]},
    }
