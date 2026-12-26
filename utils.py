"""三個頁面共用的函式：讀資料、存評論、產生地圖連結。
Flask 版：這個檔案已經不 import streamlit，可以單獨用 python 測試。"""
import re
import time
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import pandas as pd

import config
from i18n import t   # 多國語言：t('中文') 依使用者選的語言翻譯，找不到就回傳中文
from time_utils import to_taipei, now_taipei

DATA_DIR = Path(__file__).parent / "data"
RESTAURANTS_CSV = DATA_DIR / "restaurants.csv"                  # 9 間範例店，沒設定試算表時用
RESTAURANTS_BACKUP_CSV = DATA_DIR / "restaurants_backup.csv"    # 試算表的完整備份，讀不到試算表時用
REQUIRED_COLUMNS = ["shop_id", "name"]   # 店家資料至少要有這兩欄，不然一定是讀錯東西
SHEET_TIMEOUT_SECONDS = 10               # 下載試算表最多等幾秒
REVIEWS_CSV = DATA_DIR / "reviews.csv"
REVIEW_COLUMNS = ["shop_id", "nickname", "score", "comment", "time"]
TAIWAN_TZ = timezone(timedelta(hours=8))   # 台灣時間（UTC+8）
WEEKDAY_CHARS = "一二三四五六日"             # 對應 weekday()：週一 = 0 … 週日 = 6

CACHE_SECONDS = 600   # 10 分鐘內不重新讀 Google 試算表（取代 Streamlit 的 ttl=600）
_cache = {"time": 0, "df": None, "source": None}   # source：這次資料是從哪裡讀的


def data_source():
    """回傳 "sheet"（Google 試算表）、"backup"（讀不到試算表，改用備份檔）
    或 "local"（沒設定試算表，用本機 data/restaurants.csv）。"""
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


def download_sheet_csv(url):
    """從 Google 試算表下載 CSV，回傳原始的位元組（bytes）。

    新觀念：timeout=10 代表最多等 10 秒，Google 沒回應就放棄並丟出錯誤，
    不然整個網頁會一直卡著等。（原本的 pd.read_csv(網址) 沒有時間限制。）"""
    with urlopen(_sheet_csv_url(url), timeout=SHEET_TIMEOUT_SECONDS) as response:
        return response.read()


def parse_restaurants_csv(raw):
    """把下載到的 CSV 位元組轉成表格，並檢查內容像不像店家資料。

    試算表的共用權限被改成「不公開」時，Google 不會回傳錯誤，而是回傳一個登入網頁（HTML），
    所以要檢查有沒有 shop_id、name 欄位、至少一間店，不像就丟出 ValueError。"""
    df = pd.read_csv(BytesIO(raw), encoding="utf-8-sig")
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"試算表內容不對，缺少欄位：{', '.join(missing)}（可能是共用權限被改掉了）")
    if df["shop_id"].dropna().empty:
        raise ValueError("試算表裡沒有任何店家")
    return df


def load_restaurants():
    """讀取店家資料，10 分鐘內重複呼叫會直接用上次的結果。

    有設定試算表網址（.env 或 .streamlit/secrets.toml）就讀 Google 試算表，
    沒有就讀 data/restaurants.csv（9 間範例店），方便離線測試。

    讀不到試算表時（斷網、Google 擋下、試算表被刪或權限被改），網站不會壞掉：
      1. 這次開機有成功讀過 → 繼續用上次讀到的資料
      2. 從來沒讀成功過 → 改讀備份檔 data/restaurants_backup.csv
         （用 python tools/backup_restaurants.py 從試算表更新）
    """
    if _cache["df"] is not None and time.time() - _cache["time"] < CACHE_SECONDS:
        return _cache["df"].copy()

    url = config.spreadsheet_url()
    if url:
        try:
            df = parse_restaurants_csv(download_sheet_csv(url))
            _cache["source"] = "sheet"
        except Exception as error:   # 不管是哪一種錯誤，都改用備用資料
            if _cache["df"] is not None:
                print(f"[警告] 讀不到 Google 試算表（{error}），繼續使用上次讀到的店家資料")
                _cache["time"] = time.time()   # 10 分鐘後再試，不要每個請求都去等 Google
                return _cache["df"].copy()
            print(f"[警告] 讀不到 Google 試算表（{error}），改用備份檔 {RESTAURANTS_BACKUP_CSV.name}")
            df = pd.read_csv(RESTAURANTS_BACKUP_CSV, encoding="utf-8-sig")
            _cache["source"] = "backup"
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

def location_label(shop):
    """店家卡片上顯示的位置：跟 location_text 一樣，但「區域」會翻譯（建築名稱、地址不翻）。

    location_text 還要拿去組 Google 地圖的搜尋網址，必須維持中文，所以另外寫一個給畫面用。
    """
    address = shop.get("address")
    if pd.notna(address):
        return address
    area, building = shop.get("area"), shop.get("building")
    parts = [t(str(area)) if pd.notna(area) else None, building]
    return " ".join(str(p) for p in parts if pd.notna(p))


def note_text(note):
    """試算表的備註：用「；」切開，每一句各自翻譯，再接回去；空的回傳 None。

    備註大多是固定的幾句話（例如「資料來源：OpenStreetMap」「價格暫定」），en.json 有的就換成英文，
    沒有的那一句照樣顯示中文。
    """
    if note is None or str(note).strip() in ("", "nan", "None"):
        return None
    parts = [part.strip() for part in str(note).split("；") if part.strip()]
    return t("；").join(t(part) for part in parts)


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
        return t("未提供")
    return " / ".join(f"{s}-{e}" for s, e in periods)


def split_closed_days(value):
    """'六,日' → ['六', '日']；只認「一二三四五六日」這幾個字。"""
    if pd.isna(value):
        return []
    return [c for c in str(value) if c in WEEKDAY_CHARS]


def format_closed_days(value):
    """'六,日' → '週六、週日'（英文 'Sat, Sun'）；沒有公休回傳 None。

    每一天各自翻譯（en.json 裡有「週一」到「週日」），再用「、」接起來；
    「、」本身也查翻譯檔，英文會換成「, 」。
    """
    days = split_closed_days(value)
    if not days:
        return None
    return t("、").join(t("週" + d) for d in days)


def _to_minutes(text):
    hour, minute = text.split(":")
    return int(hour) * 60 + int(minute)


def is_open_now(shop, now=None):
    """True = 營業中、False = 休息中、None = 資料不足無法判斷。"""
    # 一律用台北時間判斷（伺服器在 UTC 也不會錯）；傳進來的時間如果是 UTC，也先換成台北時間
    now = to_taipei(now) if now else now_taipei()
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
    # 句子裡的數字用 {low}、{high} 佔位符，英文才能把數字放在不同位置（NT$100–200）
    if pd.isna(low):
        return t("價格未提供")
    if pd.isna(high):
        return t("{low} 元起", low=int(low))
    return t("{low}–{high} 元", low=int(low), high=int(high))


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
