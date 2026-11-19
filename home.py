
import streamlit as st
from pathlib import Path

from ui import set_page_style


set_page_style()

ASSET_DIR = Path("assets")


def show_image(filename, width):
    path = ASSET_DIR / filename

    if path.exists():
        st.image(str(path), width=width)


# Logo
show_image("logo.png", 75)

st.write("")

# 主標題
st.markdown("""
<div style="
    text-align: center;
    margin-top: 45px;
    margin-bottom: 25px;
    color: black;
    font-size: 42px;
    font-weight: 900;
    line-height: 1.3;
">
    Welcome to<br>
    NTHU EAT !
</div>
""", unsafe_allow_html=True)

# 吉祥物
col1, col2 = st.columns(2)

with col1:
    show_image("mascot.png", 130)

with col2:
    show_image("panda.png", 130)

st.write("")
st.write("")

# 功能按鈕
col1, col2, col3 = st.columns([1, 2, 1])

with col2:

    if st.button("↳ 餐廳資訊", use_container_width=True):
        st.switch_page("app_pages/info.py")

    if st.button("↳ 評分留言", use_container_width=True):
        st.switch_page("app_pages/review.py")

    if st.button("↳ 吃什麼骰子", use_container_width=True):
        st.switch_page("app_pages/dice.py")
