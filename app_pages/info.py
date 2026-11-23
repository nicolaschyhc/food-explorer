"""成員 A：店家資訊頁（列表 + 搜尋 + 篩選 + 地圖）"""
import pandas as pd
import streamlit as st

from places_api import show_google_info
from utils import (
    all_tags, filter_by_tags, format_closed_days, format_hours,
    is_open_now, load_restaurants, location_text, map_link, show_map, split_tags,
)

st.title("🍜 店家資訊")

df = load_restaurants()

# --- 篩選條件 ---
keyword = st.text_input("搜尋店名")
selected_tags = st.pills("標籤", all_tags(df), selection_mode="multi")
max_price = st.slider("預算上限（只要有品項在預算內就算）", 50, 300, 300, step=10)
only_open = st.toggle("只看現在營業中")

# --- 套用篩選 ---
# 沒填價格的店也顯示，不然資料還沒補齊的店會整間消失
result = df[df["price_min"].isna() | (df["price_min"] <= max_price)]
result = filter_by_tags(result, selected_tags)
if keyword:
    result = result[result["name"].str.contains(keyword)]
if only_open and not result.empty:
    result = result[result.apply(lambda s: is_open_now(s) is True, axis=1)]
st.caption(f"共 {len(result)} 間店")

# --- 地圖：顯示篩選後的店家 ---
show_map(result)

# --- 顯示結果 ---
for _, shop in result.iterrows():
    with st.container(border=True):
        badge = {True: "🟢 營業中", False: "🔴 休息中"}.get(is_open_now(shop), "")
        st.subheader(f"{shop['name']}　{badge}")
        st.write(f"位置：{location_text(shop)}")
        st.write(f"營業時間：{format_hours(shop['hours'])}")
        closed = format_closed_days(shop["closed_days"])
        if closed:
            st.write(f"公休：{closed}")
        if pd.notna(shop["note"]):
            st.write(f"備註：{shop['note']}")
        place_id = shop.get("place_id")
        if pd.notna(place_id) and str(place_id).strip():  # 沒有 place_id 的店不顯示開關
            if st.toggle("顯示 Google 即時資訊", key=f"google_{shop['shop_id']}"):
                show_google_info(place_id)
        st.link_button("在 Google 地圖開啟", map_link(shop["name"], location_text(shop)))
