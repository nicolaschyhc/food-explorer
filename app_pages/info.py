"""成員 A：店家資訊頁（列表 + 搜尋 + 篩選 + 地圖）"""
import pandas as pd
import streamlit as st

from utils import load_restaurants, map_link, show_map

st.title("🍜 店家資訊")

df = load_restaurants()

# --- 篩選條件 ---
keyword = st.text_input("搜尋店名")
categories = st.multiselect("類別", sorted(df["category"].unique()))
max_price = st.slider("預算上限（只要有品項在預算內就算）", 50, 300, 300, step=10)

# --- 套用篩選 ---
result = df[df["price_min"] <= max_price]
if categories:
    result = result[result["category"].isin(categories)]
if keyword:
    result = result[result["name"].str.contains(keyword)]

st.caption(f"共 {len(result)} 間店")

# --- 地圖：顯示篩選後的店家 ---
show_map(result)

# --- 顯示結果 ---
for _, shop in result.iterrows():
    with st.container(border=True):
        st.subheader(shop["name"])
        st.write(f"類別：{shop['category']}　價位：{shop['price_min']}–{shop['price_max']} 元")
        st.write(f"位置：{shop['area']} {shop['building']}　營業時間：{shop['hours']}")
        if pd.notna(shop["closed_days"]):
            st.write("公休：週" + shop["closed_days"].replace(",", "、"))
        if pd.notna(shop["note"]):
            st.write(f"備註：{shop['note']}")
        st.link_button(
            "在 Google 地圖開啟",
            map_link(shop["name"], f"{shop['area']} {shop['building']}"),
        )
