"""吃什麼骰子：依類別與預算隨機推薦一間店"""
import pandas as pd
import streamlit as st

from ui import bottom_nav, header, home_button, set_page_style
from utils import (
    all_tags, filter_by_tags, load_restaurants,
    location_text, map_link, show_map, split_tags, is_open_now, price_text,
)

set_page_style()
header("No Idea?", show_home=False)
home_button()

# 本頁樣式：Roll 黑框、類別選中的標籤黑底白字
st.markdown("""
<style>
.st-key-roll button{ border: 2px solid #111 !important; font-weight:700 !important; }

/* 固定用淺色配色，避免手機瀏覽器依系統深淺色模式自動改顏色 */
:root, html, body{ color-scheme: only light !important; }

/* 選中的標籤：背景和文字顏色都寫死，淺色/深色模式都是黑底白字 */
.st-key-card_dice div[data-baseweb="select"] span[data-baseweb="tag"],
.st-key-card_dice div[data-baseweb="select"] [data-baseweb="tag"]{
    background-color: #111 !important;
    color: #fff !important;
    -webkit-text-fill-color: #fff !important;
}
.st-key-card_dice div[data-baseweb="select"] [data-baseweb="tag"] span,
.st-key-card_dice div[data-baseweb="select"] [data-baseweb="tag"] div,
.st-key-card_dice div[data-baseweb="select"] [data-baseweb="tag"] p{
    background-color: transparent !important;
    color: #fff !important;
    -webkit-text-fill-color: #fff !important;
    opacity: 1 !important;
}
.st-key-card_dice div[data-baseweb="select"] [data-baseweb="tag"] svg,
.st-key-card_dice div[data-baseweb="select"] [data-baseweb="tag"] svg *{
    fill: #fff !important; color: #fff !important;
}
</style>
""", unsafe_allow_html=True)

try:
    df = load_restaurants()
except Exception:
    st.error("暫時讀不到店家資料，請檢查網路連線後重新整理頁面。")
    bottom_nav()
    st.stop()

if df is None or df.empty:
    st.info("目前還沒有店家資料，請稍後再試。")
    bottom_nav()
    st.stop()

st.session_state.setdefault("dice_shop_id", None)
st.session_state.setdefault("dice_empty", False)

with st.container(key="card_dice"):
    try:
        tag_options = list(all_tags(df))
    except Exception:
        tag_options = []
        st.warning("標籤暫時讀取失敗，仍可直接擲骰子。")

    selected_tags = st.multiselect("店家類別（不選＝全部）", tag_options,
                                   placeholder="Choose options")
    max_price = st.slider("預算上限", 50, 300, 150, step=10)
    only_open = st.toggle("只從現在營業中的店抽")
    include_unknown = st.toggle("包含價格未知的店", value=True,
                                help="還有很多店沒填價格，關掉的話只會從有價格的店裡抽")

    _, mid, _ = st.columns([1, 1, 1])
    with mid:
        roll = st.button("Roll", key="roll", use_container_width=True)

    if roll:
        try:
            price_min = pd.to_numeric(df["price_min"], errors="coerce")
            in_budget = price_min <= max_price
            if include_unknown:
                in_budget = in_budget | price_min.isna()
            pool = filter_by_tags(df[in_budget], selected_tags)
            if only_open and not pool.empty:
                pool = pool[pool.apply(lambda s: is_open_now(s) is True, axis=1)]
            if pool.empty:
                st.session_state["dice_shop_id"] = None
                st.session_state["dice_empty"] = True
            else:
                st.session_state["dice_shop_id"] = int(pool.sample(1).iloc[0]["shop_id"])
                st.session_state["dice_empty"] = False
        except Exception:
            st.error("擲骰子時發生問題，請調整條件後再試一次。")

    # 結果存在 session_state，地圖操作造成重跑時結果不會消失
    if st.session_state["dice_empty"]:
        st.warning("沒有符合條件的店，放寬一點條件試試看")
    elif st.session_state["dice_shop_id"] is not None:
        match = df[df["shop_id"] == st.session_state["dice_shop_id"]]
        if not match.empty:
            try:
                shop = match.iloc[0]
                st.markdown(
                    f'<div class="notfound" style="margin:12px 0 4px 0;text-align:left">'
                    f'今天我想來點： <b>{shop["name"]}</b></div>',
                    unsafe_allow_html=True,
                )
                st.write(f"{' / '.join(split_tags(shop['tags']))}｜"
                         f"{price_text(shop)}｜{location_text(shop)}")
                try:
                    show_map(match, height=220)
                except Exception:
                    st.caption("地圖暫時無法顯示")
                st.link_button("在Google地圖開啟", map_link(shop["name"], location_text(shop)))
            except Exception:
                st.warning("這間店的資料格式有誤，請再擲一次。")

bottom_nav()