"""成員 B：評分與留言"""
import uuid

import streamlit as st

######### add ##########
from review_service import add_comment
"""11/21 儲存更動"""
from review_store import load_reviews
from utils import load_restaurants
########################

st.title("⭐ 評分留言")

######### add ##########
# 每位使用者第一次進來時產生專屬代號，防洗版靠它分辨「是誰」
if "session_key" not in st.session_state:
    st.session_state["session_key"] = uuid.uuid4().hex 
##########################

shops = load_restaurants()
name_to_id = dict(zip(shops["name"], shops["shop_id"]))

# --- 新增評論 ---
with st.form("review_form", clear_on_submit=True):
    shop_name = st.selectbox("店家", list(name_to_id))
    nickname = st.text_input("暱稱", value="匿名")
    score = st.slider("評分", 1, 5, 4)
    comment = st.text_area("留言")
    submitted = st.form_submit_button("送出")

if submitted:
    ####### amend ##########
    # if comment.strip():
    #     save_review(name_to_id[shop_name], nickname, score, comment.strip())
    #     st.success("已送出！")
    # else:
    #     st.warning("請先寫一點留言")
    ok, message = add_comment(
        name_to_id[shop_name],
        nickname,
        score,
        comment,
        st.session_state["session_key"],
    )
    if ok:
        st.success(message)
    else:
        st.warning(message)
#####################################

# --- 查看評論 ---
st.divider()
view_name = st.selectbox("查看哪間店的評論", list(name_to_id), key="view_shop")
reviews = load_reviews()
shop_reviews = reviews[reviews["shop_id"] == name_to_id[view_name]]

if shop_reviews.empty:
    st.info("還沒有評論，來當第一個吧")
else:
    st.metric("平均分數", f"{shop_reviews['score'].mean():.1f} / 5", f"{len(shop_reviews)} 則評論")
    for _, r in shop_reviews.iloc[::-1].iterrows():  # 新的在上面
        with st.container(border=True):
            st.write(f"{'⭐' * int(r['score'])}　{r['nickname']}　({r['time']})")
            st.write(r["comment"])

