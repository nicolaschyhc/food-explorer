"""成員 A：店家資訊頁（列表 + 搜尋 + 篩選 + 地圖）"""
import streamlit as st

from utils import load_restaurants, map_link, show_map

st.title("🍜 店家資訊")

df = load_restaurants()

# --- 篩選條件 ---
keyword = st.text_input("搜尋店名")
categories = st.multiselect("類別", sorted(df["category"].unique()))
max_price = st.slider("最高價位", 50, 400, 400, step=10)

# --- 套用篩選 ---
result = df[df["price"] <= max_price]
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
        st.write(f"類別：{shop['category']}　價位：約 {shop['price']} 元")
        st.write(f"位置：{shop['location']}　營業時間：{shop['hours']}")
        st.link_button("在 Google 地圖開啟", map_link(shop["name"], shop["location"]))
