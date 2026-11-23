"""用 Google Places API (New) 即時查詢餐廳的營業時間和評分。

Google 規定：除了 place_id 以外，從 Places API 拿到的資料不能存進自己的資料庫。
所以這裡只在使用者點開某一間店時才去查，查到的結果只顯示、不寫回 Google Sheet。
"""
import requests
import streamlit as st

DETAILS_URL = "https://places.googleapis.com/v1/places/{place_id}"

# 只要我們會用到的欄位。欄位越多，Google 收費的等級可能越高。
FIELDS = "regularOpeningHours,rating,userRatingCount,googleMapsUri"


@st.cache_data(ttl=600, show_spinner=False)  # 10 分鐘內重複點同一間店不會重查，省額度
def get_place_details(place_id):
    """用 place_id 查一間店的資料。查不到或出錯時回傳 None。"""
    api_key = st.secrets.get("GOOGLE_PLACES_API_KEY")
    if not place_id or not api_key:
        return None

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

    if resp.status_code != 200:
        return None
    return resp.json()


def show_google_info(place_id):
    """在畫面上顯示 Google 的營業狀態、營業時間、評分。

    place_id 是空的（表單還沒填）就什麼都不顯示。
    """
    if not isinstance(place_id, str) or not place_id.strip():
        return

    info = get_place_details(place_id.strip())
    if info is None:
        st.caption("暫時查不到 Google 上的資料")
        return

    hours = info.get("regularOpeningHours", {})
    if "openNow" in hours:
        st.write("Google 顯示：現在營業中" if hours["openNow"] else "Google 顯示：現在休息中")

    if "rating" in info:
        st.write(f"Google 評分：{info['rating']}（{info.get('userRatingCount', 0)} 則評論）")

    weekday_text = hours.get("weekdayDescriptions")
    if weekday_text:
        with st.expander("營業時間"):
            for line in weekday_text:
                st.write(line)

    if "googleMapsUri" in info:
        st.link_button("在 Google Maps 開啟", info["googleMapsUri"])

    # Google 規定顯示 Places 資料時要標示來源
    st.caption("以上資料來源：Google Maps")
