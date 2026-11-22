"""評分留言頁：入口（hub）→ 寫評論（write）/ 查評論（read）"""
import uuid

import streamlit as st

from review_service import add_comment
from review_store import load_reviews
from ui import bottom_nav, header, review_card, section, set_page_style
from utils import load_restaurants

set_page_style()

# 每位使用者第一次進來時產生專屬代號，防洗版靠它分辨「是誰」
if "session_key" not in st.session_state:
    st.session_state["session_key"] = uuid.uuid4().hex

shops = load_restaurants()
name_to_id = dict(zip(shops["name"], shops["shop_id"]))
id_to_name = {v: k for k, v in name_to_id.items()}

st.session_state.setdefault("review_view", "hub")


def go(view):
    st.session_state["review_view"] = view


view = st.session_state["review_view"]

# ================= 入口：兩個按鈕 + 最近評論 =================
if view == "hub":
    header()
    flash = st.session_state.pop("flash", None)
    if flash:
        st.success(flash)

    st.button("↳  Want to comment?", key="to_write", on_click=go,
              args=("write",), use_container_width=True)
    st.button("↳  Search for comments?", key="to_read", on_click=go,
              args=("read",), use_container_width=True)

    section("Recently")
    reviews = load_reviews()
    if reviews.empty:
        st.info("還沒有評論，來當第一個吧")
    else:
        for _, r in reviews.sort_values("time").tail(2).iloc[::-1].iterrows():
            review_card(r, id_to_name.get(r["shop_id"]))

# ================= 寫評論 =================
elif view == "write":
    header("Comment freely")
    with st.container(key="card_write"):
        with st.form("review_form", clear_on_submit=True, border=False):
            shop_name = st.selectbox("店家", list(name_to_id))
            nickname = st.text_input("暱稱", placeholder="Enter some words...")
            score = st.slider("評分", 1, 5, 4)
            comment = st.text_area("留言", height=130)
            submitted = st.form_submit_button("↳  Send")

    if submitted:
        ok, message = add_comment(
            name_to_id[shop_name],
            nickname.strip() or "匿名",
            score,
            comment,
            st.session_state["session_key"],
        )
        if ok:
            st.session_state["flash"] = message
            go("hub")
            st.rerun()
        else:
            st.warning(message)

    st.button("← 返回", key="back_write", on_click=go, args=("hub",))

# ================= 查評論 =================
else:
    header("Check your restaurants")
    reviews = load_reviews()
    with st.container(key="card_read"):
        view_name = st.selectbox("店家", list(name_to_id), key="view_shop")
        shop_reviews = reviews[reviews["shop_id"] == name_to_id[view_name]]
        if shop_reviews.empty:
            st.write("尚無評論")
        else:
            st.write("平均分數")
            st.markdown(f"### {shop_reviews['score'].mean():.1f} / 5")
            st.write(f"{len(shop_reviews)} 則評論")

    for _, r in shop_reviews.iloc[::-1].iterrows():   # 新的在上面
        review_card(r)

    st.button("← 返回", key="back_read", on_click=go, args=("hub",))

bottom_nav()