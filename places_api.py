"""用 Google Places API (New) 即時查詢餐廳的營業時間和評分。

Google 規定：除了 place_id 以外，從 Places API 拿到的資料不能存進自己的資料庫。
所以這裡只在使用者點開某一間店時才去查，查到的結果只顯示、不寫回 Google Sheet。

Flask 版的變動：
- 金鑰改用 config.places_api_key()（.env 或 .streamlit/secrets.toml）
- @st.cache_data 改成下面自己寫的 _cache
- 原本的 show_google_info（畫畫面）搬到 templates/shop.html
"""
import time

import requests

import config

DETAILS_URL = "https://places.googleapis.com/v1/places/{place_id}"

# 只要我們會用到的欄位。欄位越多，Google 收費的等級可能越高。
FIELDS = "regularOpeningHours,rating,userRatingCount,googleMapsUri"


CACHE_SECONDS = 600  # 10 分鐘內重複點同一間店不會重查，省額度
_cache = {}          # {place_id: (查詢時間, 結果)}


def get_place_details(place_id):
    """用 place_id 查一間店的資料。查不到或出錯時回傳 None。"""
    api_key = config.places_api_key()
    if not isinstance(place_id, str) or not place_id.strip() or not api_key:
        return None
    place_id = place_id.strip()
    if place_id in _cache and time.time() - _cache[place_id][0] < CACHE_SECONDS:
        return _cache[place_id][1]

    try:
        resp = requests.get(
            DETAILS_URL.format(place_id=place_id),
            headers={
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": FIELDS,
            },
            params={"languageCode": "zh-TW"},
            timeout=10,
        )
    except requests.RequestException:
        return None

    result = resp.json() if resp.status_code == 200 else None
    _cache[place_id] = (time.time(), result)
    return result
