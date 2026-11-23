"""評分留言頁：入口（hub）→ 寫評論（write）/ 查評論（read）"""
import uuid

import pandas as pd
import streamlit as st

from review_service import add_comment
from review_store import load_reviews
from ui import bottom_nav, header, review_card, section, set_page_style
from utils import load_restaurants

RECENT_LIMIT: int = 8   # Recently 最多顯示幾則

set_page_style()

st.markdown("""
<style>
.st-key-home_btn{
    position: absolute !important;
    top: 0.8rem;
    right: 0.5rem;
    width: auto !important;
    z-index: 999;
}
.st-key-home_btn button{
    border: 2px solid #111 !important;
    font-weight: 700 !important;
    white-space: nowrap;
}

.st-key-to_write button, .st-key-to_read button{
    border: 2px solid #111 !important; font-weight: 700 !important;
}
</style>
""", unsafe_allow_html=True)

# 每位使用者第一次進來時產生專屬代號，防洗版靠它分辨「是誰」
if "session_key" not in st.session_state:
    st.session_state["session_key"] = uuid.uuid4().hex


def parse_time(value: object) -> pd.Timestamp:
    """逐筆解析時間，格式不同也各自處理；解析不了就回傳 NaT。"""
    try:
        t = pd.to_datetime(str(value).strip())
        if t is pd.NaT:
            return pd.NaT
        if t.tzinfo is not None:
            t = t.tz_convert("Asia/Taipei").tz_localize(None)
        return t
    except Exception:
        return pd.NaT


def latest_reviews(data: pd.DataFrame, limit: int) -> pd.DataFrame:
    """依時間由新到舊取前 limit 筆；時間解析失敗的排後面，同時間則後寫入的在前。"""
    data = data.copy()
    data["_t"] = data["time"].map(parse_time) if "time" in data.columns else pd.NaT
    data["_pos"] = range(len(data))
    data = data.sort_values(["_t", "_pos"], ascending=[False, False], na_position="last")
    return data.head(limit)


st.session_state.setdefault("review_view", "hub")


def go(view: str) -> None:
    st.session_state["review_view"] = view


view = st.session_state["review_view"]

# 頁首：依目前子頁面決定標籤文字；首頁按鈕自己放
header_label = {"hub": None, "write": "Comment freely"}.get(view, "Check your restaurants")
header(header_label, show_home=False)
with st.container(key="home_btn"):
    if st.button("🏠 首頁", key="home_btn_inner"):
        st.switch_page("home.py")

try:
    shops = load_restaurants()
    name_to_id = dict(zip(shops["name"], shops["shop_id"]))
    id_to_name = {v: k for k, v in name_to_id.items()}
except Exception:
    st.error("暫時讀不到店家資料，請檢查網路連線後重新整理頁面。")
    bottom_nav()
    st.stop()

if not name_to_id:
    st.info("目前還沒有店家資料，請稍後再試。")
    bottom_nav()
    st.stop()

# ================= 入口：兩個按鈕 + 最近評論 =================
if view == "hub":
    flash = st.session_state.pop("flash", None)
    if flash:
        st.success(flash)

    st.button("Want to comment?", key="to_write", on_click=go,
              args=("write",), use_container_width=True)
    st.button("Search for comments?", key="to_read", on_click=go,
              args=("read",), use_container_width=True)

    section("Recently")
    try:
        reviews = load_reviews()
    except Exception:
        reviews = None
        st.warning("評論暫時讀取失敗，請稍後重新整理。")

    if reviews is not None:
        if reviews.empty:
            st.info("還沒有評論，來當第一個吧")
        else:
            try:
                for _, r in latest_reviews(reviews, RECENT_LIMIT).iterrows():
                    review_card(r, id_to_name.get(r["shop_id"]))
            except Exception:
                st.warning("部分評論的格式有誤，暫時無法顯示。")

# ================= 寫評論 =================
elif view == "write":
    with st.container(key="card_write"):
        with st.form("review_form", clear_on_submit=True, border=False):
            shop_name = st.selectbox("店家", list(name_to_id))
            nickname = st.text_input("暱稱", placeholder="Enter some words...")
            score = st.slider("評分", 1, 5, 4)
            comment = st.text_area("留言", height=130)
            submitted = st.form_submit_button("Send")

    if submitted:
        try:
            ok, message = add_comment(
                name_to_id[shop_name],
                nickname.strip() or "匿名",
                score,
                comment,
                st.session_state["session_key"],
            )
        except Exception:
            ok, message = False, "送出失敗，請檢查網路連線後再試一次。"
        if ok:
            st.session_state["flash"] = message
            go("hub")
            st.rerun()
        else:
            st.warning(message)

    st.button("← 返回", key="back_write", on_click=go, args=("hub",))

# ================= 查評論 =================
else:
    try:
        reviews = load_reviews()
    except Exception:
        reviews = pd.DataFrame(columns=["shop_id", "nickname", "score", "comment", "time"])
        st.warning("評論暫時讀取失敗，請稍後重新整理。")

    with st.container(key="card_read"):
        view_name = st.selectbox("店家", list(name_to_id), key="view_shop")
        shop_reviews = reviews[reviews["shop_id"] == name_to_id[view_name]]
        if shop_reviews.empty:
            st.write("尚無評論")
        else:
            st.write("平均分數")
            st.markdown(f"### {pd.to_numeric(shop_reviews['score'], errors='coerce').mean():.1f} / 5")
            st.write(f"{len(shop_reviews)} 則評論")

    for _, r in shop_reviews.iloc[::-1].iterrows():   # 新的在上面
        review_card(r)

    st.button("← 返回", key="back_read", on_click=go, args=("hub",))

bottom_nav()