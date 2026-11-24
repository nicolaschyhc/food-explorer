"""全站共用的外觀：樣式、頁首、底部導覽列、評論卡片。"""
import html
from pathlib import Path

import streamlit as st

from utils import format_review_time

ASSET_DIR = Path(__file__).parent / "assets"


def asset(filename):
    """回傳 assets/ 裡圖片的路徑；檔案不存在回傳 None。"""
    path = ASSET_DIR / filename
    return str(path) if path.exists() else None


def set_page_style():
    st.markdown("""
<style>
/* ---------- 背景與版面 ---------- */
[data-testid="stAppViewContainer"] { background-color: #FF896E; }
/* 頂部的 Streamlit 標題列雖然透明，仍會擋住下面的點擊（例如右上角的首頁按鈕），
   工具列已經隱藏，所以直接讓它不接收點擊 */
[data-testid="stHeader"] { background: transparent; pointer-events: none; }
[data-testid="stToolbar"], [data-testid="stSidebar"],
[data-testid="stSidebarCollapsedControl"] { display: none; }
.block-container { max-width: 430px; padding: 20px 20px 110px 20px; }
html, body { overflow-x: hidden; }

/* ---------- 文字 ---------- */
h1, h2, h3, p, label, span, li { color: #111111; }
.logo { font-family: "Brush Script MT", cursive; font-size: 1.9rem;
        font-weight: 900; line-height: 1; letter-spacing: 1px; }
.pill { display: inline-block; background: #2b2b2b; color: #ffffff;
        border-radius: 8px; padding: 3px 12px; font-family: serif;
        font-size: 1.05rem; margin: 6px 0 14px 0; }
.sec { font-family: serif; font-size: 1.1rem; margin: 18px 0 6px 0; }
.welcome { text-align: center; font-size: 2.6rem; font-weight: 900;
           line-height: 1.2; margin: 40px 0 24px 0; letter-spacing: 1px; }

/* ---------- 按鈕（米黃色圓角） ---------- */
.stButton button {
    background-color: #FAF3C8; color: #111111; border: none;
    border-radius: 999px; min-height: 2.8rem; font-weight: 600;
}
.stButton button p { color: #111111; font-size: 1.02rem; }
.stButton button:hover { background-color: #FFE9A8; color: #111111; }

/* 深色小膠囊按鈕（Hot / Fastest） */
.st-key-hot button, .st-key-fast button {
    background-color: #2b2b2b; border-radius: 8px;
    min-height: 2.2rem; padding: 0 8px;
}
.st-key-hot button p, .st-key-fast button p {
    color: #ffffff; font-size: 0.9rem; white-space: nowrap;
}
.st-key-hot button:hover, .st-key-fast button:hover { background-color: #444444; }

/* 在 Google 地圖開啟 */
.stLinkButton a, [data-testid^="stBaseLinkButton"] {
    background-color: #2b2b2b; border: none; border-radius: 8px;
}
.stLinkButton a p, [data-testid^="stBaseLinkButton"] p { color: #ffffff; }

/* ---------- 輸入元件 ---------- */
div[data-baseweb="select"] > div, div[data-baseweb="base-input"],
div[data-baseweb="textarea"] {
    background-color: #D9D9D9; border-radius: 8px; border: 1px solid #222222;
}
div[data-baseweb="base-input"] input, textarea { background-color: transparent; }
/* 搜尋框：米黃色大圓角 */
.st-key-q div[data-baseweb="base-input"] {
    background-color: #FAF3C8; border-radius: 999px; border: none;
    min-height: 2.8rem; padding-left: 8px;
}

/* ---------- 白色卡片 ---------- */
[class*="st-key-card"] {
    background: #ffffff; border-radius: 12px; padding: 16px; margin-bottom: 14px;
}
.rcard { background: #ffffff; border-radius: 4px; padding: 14px 16px;
         margin: 12px 0; }
.rcard .meta { font-family: serif; font-size: 0.85rem; }
.rcard .stars { color: #FFD400; text-shadow: 0 0 1px #a08c00; }
.rcard .body { margin-top: 8px; word-break: break-word; }

/* 找不到結果 */
.notfound { text-align: center; background: #D9D9D9; border: 1px solid #222;
            border-radius: 6px; padding: 6px 10px; margin: 36px 40px 14px 40px; }

/* ---------- 底部導覽列 ---------- */
.st-key-bottom_nav {
    position: fixed; bottom: 8px; left: 50%; transform: translateX(-50%);
    width: min(100%, 430px); z-index: 999; background-color: #DCDCDC;
    border-radius: 14px; padding: 8px 10px;
    box-shadow: 0 -2px 8px rgba(0,0,0,0.08);
}
.st-key-bottom_nav button {
    background-color: #ffffff; border: 1px solid #333333;
    border-radius: 25px; min-height: 36px;
}
/* 手機（寬度 < 640px）時 Streamlit 會把欄位改成上下排，這裡強制三個按鈕維持左右並排 */
.st-key-bottom_nav [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important; gap: 8px !important;
}
.st-key-bottom_nav [data-testid="stColumn"],
.st-key-bottom_nav [data-testid="column"] {
    width: auto !important; flex: 1 1 0 !important; min-width: 0 !important;
}
/* 手機上 Streamlit Community Cloud 會在右下角放「Hosted with Streamlit」標誌
   （擁有者看到的是「Manage app」按鈕）。它在 app 外層的網頁上，
   app 的 CSS 改不到，所以手機版把導覽列往上移，讓開右下角 */
@media (max-width: 640px) {
    .st-key-bottom_nav { bottom: calc(60px + env(safe-area-inset-bottom)); }
    .block-container { padding-bottom: 170px; }
}
.st-key-home_link { display: flex; justify-content: flex-end; }
.st-key-home_link a, .st-key-home_link a p {
    color: #111 !important; font-weight: 700 !important;
    text-decoration: none !important;
}
</style>
""", unsafe_allow_html=True)


# def header(label=None, show_home=True):
#     """頁首：左上 Logo（可選：右上回首頁）＋深色標籤。"""
#     left, right = st.columns([1, 1])
#     with left:
#         img = asset("logo.png")
#         if img:
#             st.image(img, width=70)
#         else:
#             st.markdown('<div class="logo">NTHU<br>EAT</div>', unsafe_allow_html=True)
#     with right:
#         if show_home:
#             st.page_link("home.py", label="首頁", icon="🏠")
#     if label:
#         st.markdown(f'<span class="pill">{html.escape(label)}</span>',
#                     unsafe_allow_html=True)
def header(label=None, show_home=True):
    """頁首：左上 Logo（可選：右上回首頁）＋深色標籤。"""
    left, right = st.columns([1, 1])
    with left:
        img = asset("logo.png")
        if img:
            st.image(img, width=70)
        else:
            st.markdown('<div class="logo">NTHU<br>EAT</div>', unsafe_allow_html=True)
    with right:
        if show_home:
            with st.container(key="home_link"):
                st.page_link("home.py", label="首頁", icon="🏠")
    if label:
        st.markdown(f'<span class="pill">{html.escape(label)}</span>',
                    unsafe_allow_html=True)
        

def home_button():
    """右上角的「🏠 首頁」按鈕（三個功能頁共用，位置與樣式一致）。
    要在 header(..., show_home=False) 之後呼叫。"""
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
</style>
""", unsafe_allow_html=True)
    with st.container(key="home_btn"):
        if st.button("🏠 首頁", key="home_btn_inner"):
            st.switch_page("home.py")


def section(title):
    st.markdown(f'<div class="sec">{html.escape(title)}</div>', unsafe_allow_html=True)


def review_card(r, shop_name=None):
    """一則評論（白色卡片）。所有使用者輸入都先 escape。"""
    stars = "★" * int(r["score"])
    shop = f"　{html.escape(str(shop_name))}" if shop_name else ""
    st.markdown(
        f'<div class="rcard"><div class="meta"><span class="stars">{stars}</span>'
        f'　{html.escape(str(r["nickname"]))}　{format_review_time(r["time"])}{shop}</div>'
        f'<div class="body">{html.escape(str(r["comment"]))}</div></div>',
        unsafe_allow_html=True,
    )


def bottom_nav():
    """底部導覽列：餐廳 / 評分 / 骰子"""
    with st.container(key="bottom_nav"):
        c1, c2, c3 = st.columns(3)
        with c1:
            if st.button("餐廳", key="nav_info", use_container_width=True):
                st.switch_page("app_pages/info.py")
        with c2:
            if st.button("評分", key="nav_review", use_container_width=True):
                st.switch_page("app_pages/review.py")
        with c3:
            if st.button("骰子", key="nav_dice", use_container_width=True):
                st.switch_page("app_pages/dice.py")
