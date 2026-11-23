"""店家資訊頁：搜尋 / 類別 / 熱門 / 預算 / 最快 → 搜尋結果（地圖＋店家卡片）"""
import pandas as pd
import streamlit as st

from places_api import show_google_info
from review_store import load_reviews
from ui import asset, bottom_nav, header, section, set_page_style
from utils import (
    filter_by_tags, format_closed_days, format_hours, is_open_now,
    load_restaurants, location_text, map_link, price_text, show_map, split_tags,
)

# ============ 可自行調整 ============
CATEGORIES = [("🍱", "便當"), ("🍜", "麵類"), ("🍳", "早餐")]   # (圖示, 對應的標籤名稱)
FASTEST_SHOP = "一番快餐"                                       # 「Fastest」要推薦的店
# ====================================

set_page_style()
header("Search")

df = load_restaurants()
reviews = load_reviews()

# --- 狀態：搜尋字、類別、預算、只看營業中 ---
st.session_state.setdefault("q", "")
st.session_state.setdefault("cat", None)
st.session_state.setdefault("budget", 300)
st.session_state.setdefault("only_open", False)


def set_q(value):
    st.session_state["q"] = value


def set_cat(value):
    st.session_state["cat"] = value


def reset_all():
    st.session_state["q"] = ""
    st.session_state["cat"] = None
    st.session_state["budget"] = 300
    st.session_state["only_open"] = False


st.text_input("搜尋", key="q", placeholder="🔍  Search", label_visibility="collapsed")

keyword = st.session_state["q"].strip()
cat = st.session_state["cat"]
results_mode = (
    bool(keyword)
    or cat is not None
    or st.session_state["budget"] < 300
    or st.session_state["only_open"]
)

if results_mode:
    st.button("← 返回", key="back", on_click=reset_all)
else:
    # ---------- Categories ----------
    section("Categories")
    for col, (icon, tag) in zip(st.columns(len(CATEGORIES)), CATEGORIES):
        with col:
            st.button(f"{icon} {tag}", key=f"cat_{tag}", on_click=set_cat,
                      args=(tag,), use_container_width=True)

    # ---------- Hot：評論最多的三間店 ----------
    section("Hot")
    id_to_name = dict(zip(df["shop_id"], df["name"]))
    hot = [id_to_name[i] for i in reviews["shop_id"].value_counts().index
           if i in id_to_name][:3] or list(df["name"][:3])
    with st.container(key="hot"):
        for col, name in zip(st.columns(len(hot)), hot):
            with col:
                st.button(name, key=f"hot_{name}", on_click=set_q,
                          args=(name,), use_container_width=True)

# ---------- Budgets ----------
section("Budgets（預算上限）")
st.slider("預算上限", 50, 300, step=10, key="budget", label_visibility="collapsed")
st.toggle("只看現在營業中", key="only_open")

if not results_mode:
    # ---------- Fastest ----------
    section("Fastest")
    left, right = st.columns(2)
    with left:
        with st.container(key="fast"):
            st.button(FASTEST_SHOP, key="fast_btn", on_click=set_q, args=(FASTEST_SHOP,))
    with right:
        img = asset("fastest.png")
        if img:
            st.image(img, use_container_width=True)
else:
    # ---------- 套用篩選 ----------
    # 沒填價格的店也顯示，不然資料還沒補齊的店會整間消失
    result = df[df["price_min"].isna() | (df["price_min"] <= st.session_state["budget"])]
    if cat:
        result = filter_by_tags(result, [cat])
    if keyword:
        result = result[result["name"].str.contains(keyword, regex=False, na=False)]
    if st.session_state["only_open"] and not result.empty:
        result = result[result.apply(lambda s: is_open_now(s) is True, axis=1)]

    if result.empty:
        st.markdown('<div class="notfound">找不到符合的項目</div>', unsafe_allow_html=True)
        img = asset("sad_panda.png")
        if img:
            _, mid, _ = st.columns([1, 1, 1])
            with mid:
                st.image(img, use_container_width=True)
        else:
            st.markdown("<div style='font-size:5rem;text-align:center'>🐼</div>",
                        unsafe_allow_html=True)
    else:
        st.caption(f"共 {len(result)} 間店")
        show_map(result, height=250)
        for i, (_, shop) in enumerate(result.iterrows()):
            with st.container(key=f"card_shop_{i}"):
                badge = {True: "🟢 營業中", False: "🔴 休息中"}.get(is_open_now(shop), "")
                st.subheader(f"{shop['name']}　{badge}")
                lines = [
                    f"類別：{' / '.join(split_tags(shop['tags']))}",
                    f"價位：{price_text(shop)}",
                    f"位置：{location_text(shop)}",
                    f"營業時間：{format_hours(shop['hours'])}",
                ]
                closed = format_closed_days(shop["closed_days"])
                if closed:
                    lines.append(f"公休：{closed}")
                if str(shop.get("note", "")) not in ("", "nan", "None"):
                    lines.append(f"備註：{shop['note']}")
                st.markdown("  \n".join(lines))
                place_id = shop.get("place_id")
                if pd.notna(place_id) and str(place_id).strip():  # 沒有 place_id 的店不顯示開關
                    if st.toggle("顯示 Google 即時資訊", key=f"google_{shop['shop_id']}"):
                        show_google_info(place_id)
                st.link_button("在Google地圖開啟",
                               map_link(shop["name"], location_text(shop)))

bottom_nav()