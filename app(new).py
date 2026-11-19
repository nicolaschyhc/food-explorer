"""NTHU EAT 入口首頁（Welcome 畫面 + 三個功能按鈕）"""
import os

import streamlit as st

st.set_page_config(page_title="NTHU EAT", page_icon="🍜", layout="centered")

# ============ 可自行調整的設定 ============
PIG_IMG = "assets/pig.png"        # 左邊的手繪小豬（沒有就用 emoji）
PANDA_IMG = "assets/panda.png"    # 右邊的熊貓（沒有就用 emoji）
PAGES = [
    ("↳  餐廳資訊", "pages/1_餐廳資訊.py"),
    ("↳  評分留言", "pages/2_評分.py"),
    ("↳  吃什麼骰子", "pages/3_骰子.py"),
]
# =========================================

st.markdown(
    """
<style>
[data-testid="stSidebar"], [data-testid="stSidebarNav"],
[data-testid="collapsedControl"], header { display: none; }
.stApp { background: #FF8A65; }
.block-container { max-width: 430px; padding: 1.2rem 1.2rem 3rem 1.2rem; }
h1, h2, h3, p, label, span, div { color: #1a1a1a; }
.logo { font-family: "Brush Script MT", cursive; font-size: 2rem;
        font-weight: 900; line-height: 1; letter-spacing: 1px; }
.welcome { font-size: 2.8rem; font-weight: 900; line-height: 1.15;
           margin: 3rem 0 2rem 0; letter-spacing: 1px; }
[class*="st-key-home_"] button {
    background: #FAF3C8; color: #1a1a1a; border: none;
    border-radius: 999px; height: 3rem;
}
[class*="st-key-home_"] button p { color: #1a1a1a; font-size: 1.05rem; }
</style>
""",
    unsafe_allow_html=True,
)

st.markdown('<div class="logo">NIHU<br>EAT</div>', unsafe_allow_html=True)
st.markdown('<div class="welcome">Welcome to<br>NTHU EAT !</div>',
            unsafe_allow_html=True)

# 插圖
left, right = st.columns(2)
for col, path, emoji in ((left, PIG_IMG, "🐷"), (right, PANDA_IMG, "🐼")):
    with col:
        if os.path.exists(path):
            st.image(path, use_container_width=True)
        else:
            st.markdown(f"<div style='font-size:5rem;text-align:center'>{emoji}</div>",
                        unsafe_allow_html=True)

st.write("")

# 三個功能按鈕
for i, (label, path) in enumerate(PAGES):
    _, mid, _ = st.columns([1, 3, 1])
    with mid:
        if st.button(label, key=f"home_{i}", use_container_width=True):
            st.switch_page(path)
