"""成員 C：吃什麼骰子（依條件隨機推薦）"""
import streamlit as st

from utils import (
    all_tags, filter_by_tags, load_restaurants,
    location_text, map_link, show_map, split_tags, is_open_now
)

st.title("🎲 吃什麼骰子")

df = load_restaurants()

selected_tags = st.pills("標籤", all_tags(df), selection_mode="multi")
max_price = st.slider("預算上限", 50, 300, 150, step=10)    #滑桿參數:標籤、最小值、最大值、預設值和每次移動的間隔
only_open = st.toggle("只從現在營業中的店抽")
if st.button("擲骰子！"):
    pool = df[df["price_min"] <= max_price]
    pool = filter_by_tags(pool, selected_tags)
    if only_open and not pool.empty:
        pool = pool[pool.apply(lambda s: is_open_now(s) is True, axis=1)]
    if pool.empty:
        st.warning("沒有符合條件的店，放寬一點條件試試看")
    else:
        shop = pool.sample(1).iloc[0]  # 隨機抽一間
        st.success(f"今天吃：{shop['name']}")
        st.write(
            f"{' / '.join(split_tags(shop['tags']))}｜{shop['price_min']}–{shop['price_max']} 元"
            f"｜{location_text(shop)}"
        )

        # 這裡用 st.map 而不是 folium：
        # 地圖元件被操作時會讓頁面重跑，按鈕狀態會消失，結果就不見了
        one = pool[pool["shop_id"] == shop["shop_id"]].dropna(subset=["lat", "lon"])
        if not one.empty:
            st.map(one)

        st.link_button(
            "在 Google 地圖開啟",
            map_link(shop["name"], f"{shop['area']} {shop['building']}"),
        )
