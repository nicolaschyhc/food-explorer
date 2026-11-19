"""成員 B：評分與留言（App 風格：首頁 / 寫評論 / 查評論）"""
import streamlit as st

from utils import load_restaurants, load_reviews, save_review

try:
    st.set_page_config(page_title="NIHU EAT", page_icon="⭐", layout="centered")
except Exception:  # 多頁式 app 若主程式已呼叫過就略過
    pass

# ============ 可自行調整的設定 ============
NAV_PAGES = [
    ("餐廳", "pages/1_餐廳資訊.py"),
    ("評分", "pages/2_評分.py"),
    ("骰子", "pages/3_骰子.py"),
]
RECENT_COUNT = 2   # 首頁「Recently」顯示幾則
# =========================================

# ---------- 樣式 ----------
st.markdown(
    """
<style>
[data-testid="stSidebar"], [data-testid="stSidebarNav"],
[data-testid="collapsedControl"], header { display: none; }
.stApp { background: #FF8A65; }
.block-container { max-width: 430px; padding: 1.2rem 1.2rem 6rem 1.2rem; }
h1, h2, h3, p, label, span, div { color: #1a1a1a; }
.logo { font-family: "Brush Script MT", cursive; font-size: 2rem;
        font-weight: 900; line-height: 1; letter-spacing: 1px; }
.sec-title { font-family: serif; font-size: 1.05rem; margin: 2rem 0 .4rem 0; }

/* 頁面標籤（Comment freely / Check your restaurants） */
.tag { display: inline-block; background: #2b2b2b; color: #fff !important;
       border-radius: 10px; padding: .2rem .7rem; margin: .6rem 0 1rem 0;
       font-family: serif; font-size: 1.1rem; }

/* 首頁大按鈕：奶油色膠囊 */
[class*="st-key-go_"] button, .stFormSubmitButton button, .st-key-back button {
    background: #FAF3C8; color: #1a1a1a; border: 1px solid #1a1a1a;
    border-radius: 999px;
}
[class*="st-key-go_"] button { height: 3.4rem; border: none; }
[class*="st-key-go_"] button p { font-size: 1.15rem; color: #1a1a1a; }
.stFormSubmitButton button p, .st-key-back button p { color: #1a1a1a; }

/* 白色卡片 */
[data-testid="stForm"], .st-key-summary, [class*="st-key-rv_"] {
    background: #fff; border: none; border-radius: 6px; padding: 1.2rem 1.4rem;
}
[class*="st-key-rv_"] { margin-top: 1rem; }
[class*="st-key-rv_"] p { margin: .1rem 0; }
.stars { color: #FFE600; margin-right: .4rem; }
.meta { font-family: serif; font-size: .85rem; }
.score { font-size: 1.6rem; font-family: serif; }

/* 輸入元件：灰色底 */
div[data-baseweb="select"] > div, div[data-baseweb="input"],
div[data-baseweb="textarea"], textarea, input {
    background: #d9d9d9 !important; color: #1a1a1a !important;
}

/* 底部導覽列 */
.st-key-bottom_nav {
    position: fixed; bottom: 0; left: 50%; transform: translateX(-50%);
    width: 100%; max-width: 430px; background: #d9d9d9;
    border-radius: 18px 18px 0 0; padding: .6rem 1rem; z-index: 999;
}
.st-key-bottom_nav a, .st-key-bottom_nav button {
    background: #fff; border: 1px solid #000; border-radius: 999px;
    justify-content: center; color: #000;
}
</style>
""",
    unsafe_allow_html=True,
)

shops = load_restaurants()
name_to_id = dict(zip(shops["name"], shops["shop_id"]))
id_to_name = {v: k for k, v in name_to_id.items()}

# ---------- 狀態 ----------
st.session_state.setdefault("rv_page", "home")  # home / comment / search


def go(page: str):
    st.session_state["rv_page"] = page


def bottom_nav():
    with st.container(key="bottom_nav"):
        cols = st.columns(len(NAV_PAGES))
        for col, (label, path) in zip(cols, NAV_PAGES):
            with col:
                try:
                    st.page_link(path, label=label, use_container_width=True)
                except Exception:
                    st.button(label, key=f"nav_{label}", disabled=True,
                              use_container_width=True)


def stars(n: int) -> str:
    return f'<span class="stars">{"★" * int(n)}</span>'


def review_card(key: str, r, show_shop: bool = False):
    with st.container(key=key):
        shop = f"　{id_to_name.get(r['shop_id'], '')}" if show_shop else ""
        st.markdown(
            f"{stars(r['score'])}<span class='meta'>{r['nickname']}　{r['time']}{shop}</span>",
            unsafe_allow_html=True,
        )
        st.write(r["comment"])


# ---------- 頂部 ----------
st.markdown('<div class="logo">NIHU<br>EAT</div>', unsafe_allow_html=True)
page = st.session_state["rv_page"]

# =====================================================
#  畫面 1：評論首頁
# =====================================================
if page == "home":
    st.write("")
    st.button("↳  Want to comment?", key="go_comment", on_click=go,
              args=("comment",), use_container_width=True)
    st.button("↳  Search for comments?", key="go_search", on_click=go,
              args=("search",), use_container_width=True)

    st.markdown('<div class="sec-title">Recently</div>', unsafe_allow_html=True)
    reviews = load_reviews()
    if reviews.empty:
        st.caption("還沒有評論，來當第一個吧")
    else:
        for i, (_, r) in enumerate(reviews.iloc[::-1].head(RECENT_COUNT).iterrows()):
            review_card(f"rv_recent_{i}", r, show_shop=True)

# =====================================================
#  畫面 2：寫評論
# =====================================================
elif page == "comment":
    st.button("← 返回", key="back", on_click=go, args=("home",))
    st.markdown('<div class="tag">Comment freely</div>', unsafe_allow_html=True)

    with st.form("review_form", clear_on_submit=True):
        shop_name = st.selectbox("店家", list(name_to_id))
        nickname = st.text_input("暱稱", value="匿名", placeholder="Enter some words...")
        score = st.slider("評分", 1, 5, 4)
        comment = st.text_area("留言", height=150)
        submitted = st.form_submit_button("↳  Send")

    if submitted:
        if comment.strip():
            save_review(name_to_id[shop_name], nickname, score, comment.strip())
            st.success("已送出！")
        else:
            st.warning("請先寫一點留言")

# =====================================================
#  畫面 3：查評論
# =====================================================
else:
    st.button("← 返回", key="back", on_click=go, args=("home",))
    st.markdown('<div class="tag">Check your restaurants</div>', unsafe_allow_html=True)

    with st.container(key="summary"):
        view_name = st.selectbox("店家", list(name_to_id), key="view_shop")
        reviews = load_reviews()
        shop_reviews = reviews[reviews["shop_id"] == name_to_id[view_name]]
        if shop_reviews.empty:
            st.write("還沒有評論，來當第一個吧")
        else:
            st.write("平均分數")
            st.markdown(f"<div class='score'>{shop_reviews['score'].mean():.1f} / 5</div>",
                        unsafe_allow_html=True)
            st.caption(f"{len(shop_reviews)}則評論")

    for i, (_, r) in enumerate(shop_reviews.iloc[::-1].iterrows()):  # 新的在上面
        review_card(f"rv_{i}", r)

bottom_nav()
