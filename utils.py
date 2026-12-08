"""三個頁面共用的函式：讀資料、存評論、產生地圖連結。
Flask 版：這個檔案已經不 import streamlit，可以單獨用 python 測試。"""
import math
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd

import config

DATA_DIR = Path(__file__).parent / "data"
RESTAURANTS_CSV = DATA_DIR / "restaurants.csv"
REVIEWS_CSV = DATA_DIR / "reviews.csv"
REVIEW_COLUMNS = ["shop_id", "nickname", "score", "comment", "time"]
TAIWAN_TZ = timezone(timedelta(hours=8))   # 台灣時間（UTC+8）
WEEKDAY_CHARS = "一二三四五六日"             # 對應 weekday()：週一 = 0 … 週日 = 6

CACHE_SECONDS = 600   # 10 分鐘內不重新讀 Google 試算表（取代 Streamlit 的 ttl=600）
_cache = {"time": 0, "df": None, "source": None}   # source：這次資料是從哪裡讀的


def data_source():
    """回傳 "sheet"（Google 試算表）或 "local"（本機 data/restaurants.csv）。"""
    return _cache["source"]


def _sheet_csv_url(url):
    """把試算表的一般網址（.../edit#gid=0）轉成可以直接下載 CSV 的網址。
    試算表要設成「知道連結的任何人都能檢視」。"""
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", url)
    if not match:
        return url  # 已經是 CSV 網址就直接用
    gid = re.search(r"gid=(\d+)", url)
    csv_url = f"https://docs.google.com/spreadsheets/d/{match.group(1)}/export?format=csv"
    return csv_url + (f"&gid={gid.group(1)}" if gid else "")


def load_restaurants():
    """讀取店家資料，10 分鐘內重複呼叫會直接用上次的結果。

    有設定試算表網址（.env 或 .streamlit/secrets.toml）就讀 Google 試算表，
    沒有就讀 data/restaurants.csv，方便離線測試。
    """
    if _cache["df"] is not None and time.time() - _cache["time"] < CACHE_SECONDS:
        return _cache["df"].copy()

    url = config.spreadsheet_url()
    if url:
        df = pd.read_csv(_sheet_csv_url(url))
        _cache["source"] = "sheet"
    else:
        df = pd.read_csv(RESTAURANTS_CSV, encoding="utf-8-sig")
        _cache["source"] = "local"

    if "tags" not in df.columns and "category" in df.columns:  # 舊版 CSV 叫 category
        df["tags"] = df["category"]
    for col in ["address", "place_id", "note", "closed_days", "hours", "area", "building"]:
        if col not in df.columns:
            df[col] = None
    df = df.dropna(subset=["shop_id"]).astype({"shop_id": int})

    _cache["time"], _cache["df"] = time.time(), df
    return df.copy()


def load_reviews():
    """讀取評論；檔案還不存在時回傳空表格。"""
    if not REVIEWS_CSV.exists():
        return pd.DataFrame(columns=REVIEW_COLUMNS)
    return pd.read_csv(REVIEWS_CSV, encoding="utf-8-sig")


def save_review(shop_id, nickname, score, comment):
    """新增一筆評論。注意：部署到雲端後，本機檔案可能會被重置。"""
    new_row = pd.DataFrame([{
        "shop_id": shop_id,
        "nickname": nickname,
        "score": score,
        "comment": comment,
        "time": datetime.now(TAIWAN_TZ).strftime("%Y-%m-%d %H:%M"),
    }])
    reviews = load_reviews()
    if not reviews.empty:
        new_row = pd.concat([reviews, new_row], ignore_index=True)
    new_row.to_csv(REVIEWS_CSV, index=False, encoding="utf-8-sig")


def map_link(name, location=""):
    """產生 Google 地圖搜尋連結，不需要 API。"""
    return "https://www.google.com/maps/search/?api=1&query=" + quote(f"{name} {location}")


def map_points(df):
    """整理成地圖要用的資料：[{name, lat, lon}, ...]。沒填座標的店不畫。
    （Streamlit 版的 show_map 直接畫在頁面上；Flask 版只準備資料，畫圖交給 templates/_map.html）"""
    df = df.dropna(subset=["lat", "lon"])
    return [
        {"name": str(s["name"]), "lat": float(s["lat"]), "lon": float(s["lon"])}
        for _, s in df.iterrows()
    ]


# ------------------------------------------------------------------
# GPS 距離：可自行調整的數字
# ------------------------------------------------------------------
EARTH_RADIUS_M = 6_371_000   # 地球半徑（公尺）
WALK_M_PER_MIN = 80          # 步行速度：每分鐘 80 公尺（約時速 4.8 公里）
DETOUR_FACTOR = 1.3          # 繞路係數：實際走的路通常比直線長，時間乘上這個數字


def haversine_m(lat1, lon1, lat2, lon2):
    """用 Haversine 公式算兩個經緯度之間的「直線」距離（公尺）。
    新觀念：地球是圓的，不能把經緯度當成平面座標直接相減，
    Haversine 公式就是在球面上算兩點最短距離的方法。"""
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))   # 角度 → 弧度
    a = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def distance_text(meters):
    """350 → '直線約 350 m／步行 6 分鐘'；沒有距離（店家沒座標）回傳 None。
    步行時間 = 直線距離 ÷ 每分鐘公尺數 × 繞路係數，無條件進位，最少 1 分鐘。"""
    if meters is None or pd.isna(meters):
        return None
    minutes = max(1, math.ceil(meters / WALK_M_PER_MIN * DETOUR_FACTOR))
    rounded = round(meters, -1)            # round(…, -1)：取到 10 公尺，例如 347 → 350
    if rounded >= 1000:
        dist = f"{meters / 1000:.1f} km"   # 1 公里以上改用 km，例如 1234 → 1.2 km
    else:
        dist = f"{rounded:.0f} m"
    return f"直線約 {dist}／步行 {minutes} 分鐘"


def sort_by_distance(df, lat, lon):
    """加上 distance_m 欄位（公尺），由近到遠排序。
    沒有座標的店 distance_m 是 NaN（空值），排在最後；
    距離一樣時（例如同一棟小吃部）維持原本的順序。"""
    df = df.copy()
    shop_lat = pd.to_numeric(df["lat"], errors="coerce")
    shop_lon = pd.to_numeric(df["lon"], errors="coerce")
    df["distance_m"] = [
        haversine_m(lat, lon, a, b) if pd.notna(a) and pd.notna(b) else float("nan")
        for a, b in zip(shop_lat, shop_lon)
    ]
    # kind="stable"：穩定排序，距離相同的店不會被打亂順序
    return df.sort_values("distance_m", na_position="last", kind="stable")


def format_review_time(value):
    """'2026-11-18 12:06' → '2026 11/18 12:06'（照示意圖的格式）。"""
    try:
        dt = datetime.strptime(str(value), "%Y-%m-%d %H:%M")
    except ValueError:
        return str(value)
    return f"{dt.year} {dt.month}/{dt.day} {dt:%H:%M}"


def split_tags(value):
    """把 '台式;便當' 拆成 ['台式', '便當']；空白格回傳空串列。"""
    if pd.isna(value):
        return []
    return [t.strip() for t in str(value).split(";") if t.strip()]


def all_tags(df):
    """收集所有店家出現過的標籤（不重複、排序）。"""
    return sorted({t for v in df["tags"] for t in split_tags(v)})


def filter_by_tags(df, selected):
    """符合任一個被選取的標籤就保留；什麼都沒選 = 不篩選。"""
    if not selected:
        return df
    mask = df["tags"].apply(lambda v: any(t in selected for t in split_tags(v)))
    return df[mask]


def location_text(shop):
    """有地址就用地址，沒有就用「區域 + 建築」。"""
    address = shop.get("address")
    if pd.notna(address):
        return address
    parts = [shop.get("area"), shop.get("building")]
    return " ".join(str(p) for p in parts if pd.notna(p))

def split_hours(value):
    """'11:00-14:00;17:00-20:00' → [('11:00','14:00'), ('17:00','20:00')]"""
    if pd.isna(value):
        return []
    periods = []
    for part in str(value).split(";"):
        part = part.strip().replace("–", "-").replace("~", "-")
        if "-" not in part:
            continue
        start, end = part.split("-", 1)
        periods.append((start.strip(), end.strip()))
    return periods


def format_hours(value):
    """顯示用：多個時段用 ' / ' 連接，沒資料顯示「未提供」。"""
    periods = split_hours(value)
    if not periods:
        return "未提供"
    return " / ".join(f"{s}-{e}" for s, e in periods)


def split_closed_days(value):
    """'六,日' → ['六', '日']；只認「一二三四五六日」這幾個字。"""
    if pd.isna(value):
        return []
    return [c for c in str(value) if c in WEEKDAY_CHARS]


def format_closed_days(value):
    """'六,日' → '週六、日'；沒有公休回傳 None。"""
    days = split_closed_days(value)
    if not days:
        return None
    return "週" + "、".join(days)


def _to_minutes(text):
    hour, minute = text.split(":")
    return int(hour) * 60 + int(minute)


def is_open_now(shop, now=None):
    """True = 營業中、False = 休息中、None = 資料不足無法判斷。"""
    now = now or datetime.now(TAIWAN_TZ)
    if WEEKDAY_CHARS[now.weekday()] in split_closed_days(shop.get("closed_days")):
        return False
    periods = split_hours(shop.get("hours"))
    if not periods:
        return None
    minutes = now.hour * 60 + now.minute
    try:
        for start, end in periods:
            s, e = _to_minutes(start), _to_minutes(end)
            if s <= e:
                if s <= minutes < e:
                    return True
            elif minutes >= s or minutes < e:   # 跨午夜，例如 18:00-02:00
                return True
    except ValueError:
        return None
    return False


def price_text(shop):
    """100–200 元；只有最低價時顯示「100 元起」；都沒有顯示「價格未提供」。"""
    # 表單裡的價格可能是文字（例如 "100"）或空白，先統一轉成數字；轉不了就當作沒填
    low = pd.to_numeric(shop.get("price_min"), errors="coerce")
    high = pd.to_numeric(shop.get("price_max"), errors="coerce")
    if pd.isna(low):
        return "價格未提供"
    if pd.isna(high):
        return f"{int(low)} 元起"
    return f"{int(low)}–{int(high)} 元"


# ------------------------------------------------------------------
# 3D 校園地圖（/map）用的店家資料
# ------------------------------------------------------------------
# 地圖至少要看得到的範圍：清大校本部 + 交大光復校區（[西, 南, 東, 北]，也就是 [最小經度, 最小緯度, 最大經度, 最大緯度]）
# 店家都擠在一小塊時，地圖還是會涵蓋兩個校區
CAMPUS_BBOX = [120.983, 24.783, 121.003, 24.800]


def shops_geojson(df):
    """把店家資料轉成 GeoJSON（地圖程式通用的格式），給 /api/shops 回傳。

    新觀念：GeoJSON 是「用 JSON 描述地理位置」的標準格式。
    一個 FeatureCollection 裡有很多 Feature，每個 Feature = 一個位置（geometry）+ 它的資料（properties）。
    注意 GeoJSON 的座標順序是 [經度, 緯度]，跟平常講的「緯度, 經度」相反。

    另外附上 bbox（bounding box，外框）：所有店家和兩個校區合起來的範圍，地圖用它決定一開始要看哪裡。
    """
    # 座標可能是空白或打錯的文字，先轉成數字；轉不了就變成 NaN（空值），下面就會跳過
    df = df.assign(lat=pd.to_numeric(df["lat"], errors="coerce"),
                   lon=pd.to_numeric(df["lon"], errors="coerce"))
    df = df.dropna(subset=["lat", "lon"])   # 沒有座標的店家先跳過

    features = []
    for _, shop in df.iterrows():
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(shop["lon"]), float(shop["lat"])]},
            "properties": {
                "id": int(shop["shop_id"]),
                "name": str(shop["name"]),
                "category": "、".join(split_tags(shop["tags"])),   # 重用標籤函式：'台式;便當' → '台式、便當'
                "open": is_open_now(shop),                         # 重用營業判斷：True / False / None
                # 店在哪棟建築（地圖上建築的名稱用它）；空白的格子 pandas 會讀成 NaN，換成空字串
                "building": "" if pd.isna(shop.get("building")) else str(shop["building"]).strip(),
                # 有沒有 Google 的 place_id：有 → 店家頁看得到 Google 即時資訊，抽屜的連結文字會不一樣。
                # 只傳 True / False，不傳 place_id 本身（地圖用不到）。判斷方式跟 app.py 的 shop_card 一樣
                "has_place_id": bool(pd.notna(shop.get("place_id")) and str(shop.get("place_id")).strip()),
            },
        })

    west, south, east, north = CAMPUS_BBOX
    if not df.empty:
        west, east = min(west, df["lon"].min()), max(east, df["lon"].max())
        south, north = min(south, df["lat"].min()), max(north, df["lat"].max())

    return {
        "type": "FeatureCollection",
        "bbox": [float(west), float(south), float(east), float(north)],
        "features": features,
    }
