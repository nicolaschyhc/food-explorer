"""吃什麼骰子：依類別與預算隨機推薦一間店"""
import streamlit as st

from ui import bottom_nav, header, set_page_style
from utils import (
    all_tags, filter_by_tags, load_restaurants,
    location_text, map_link, show_map, split_tags, is_open_now,
)

set_page_style()
header("No Idea?")

df = load_restaurants()
st.session_state.setdefault("dice_shop_id", None)
st.session_state.setdefault("dice_empty", False)

with st.container(key="card_dice"):
    selected_tags = st.multiselect("店家類別（不選＝全部）", all_tags(df),
                                   placeholder="Choose options")
    max_price = st.slider("預算上限", 50, 300, 150, step=10)
    only_open = st.toggle("只從現在營業中的店抽")

    _, mid, _ = st.columns([1, 1, 1])
    with mid:
        roll = st.button("↳  Roll", key="roll", use_container_width=True)

    if roll:
        pool = filter_by_tags(df[df["price_min"] <= max_price], selected_tags)
        if only_open and not pool.empty:
            pool = pool[pool.apply(lambda s: is_open_now(s) is True, axis=1)]
        if pool.empty:
            st.session_state["dice_shop_id"] = None
            st.session_state["dice_empty"] = True
        else:
            st.session_state["dice_shop_id"] = int(pool.sample(1).iloc[0]["shop_id"])
            st.session_state["dice_empty"] = False

    # 結果存在 session_state，地圖操作造成重跑時結果不會消失
    if st.session_state["dice_empty"]:
        st.warning("沒有符合條件的店，放寬一點條件試試看")
    elif st.session_state["dice_shop_id"] is not None:
        match = df[df["shop_id"] == st.session_state["dice_shop_id"]]
        if not match.empty:
            shop = match.iloc[0]
            st.markdown(
                f'<div class="notfound" style="margin:12px 0 4px 0;text-align:left">'
                f'今天我想來點： <b>{shop["name"]}</b></div>',
                unsafe_allow_html=True,
            )
            st.write(f"{' / '.join(split_tags(shop['tags']))}｜"
                     f"{shop['price_min']}-{shop['price_max']}｜{location_text(shop)}")
            show_map(match, height=220)
            st.link_button("在Google地圖開啟", map_link(shop["name"], location_text(shop)))

bottom_nav()