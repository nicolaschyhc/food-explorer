
import streamlit as st


def set_page_style():
    """設定全站共用樣式"""

    st.markdown("""
    <style>

    /* 網頁背景 */
    [data-testid="stAppViewContainer"] {
        background-color: #FF896E;
    }

    /* 手機版內容寬度 */
    .block-container {
        max-width: 430px;
        padding-top: 20px;
        padding-bottom: 100px;
        padding-left: 20px;
        padding-right: 20px;
    }

    /* 隱藏 Streamlit 預設工具列 */
    [data-testid="stHeader"] {
        background: transparent;
    }

    [data-testid="stToolbar"] {
        display: none;
    }

    /* 標題 */
    h1, h2, h3 {
        color: #111111;
    }

    /* 搜尋框、文字輸入框 */
    div[data-testid="stTextInput"] input {
        background-color: #FFF7CE;
        border-radius: 30px;
        border: none;
        min-height: 42px;
    }

    /* 按鈕 */
    .stButton button {
        border-radius: 30px;
        border: 1px solid #222222;
        background-color: #FFF7CE;
        color: #222222;
        min-height: 42px;
        font-weight: 600;
    }

    .stButton button:hover {
        background-color: #FFE9A8;
        color: #222222;
        border-color: #222222;
    }

    /* Slider */
    div[data-testid="stSlider"] {
        padding-top: 5px;
    }

    /* 底部導覽列 */
    .st-key-bottom_nav {
        position: fixed;
        bottom: 8px;
        left: 50%;
        transform: translateX(-50%);
        width: min(100%, 430px);
        z-index: 999;
        background-color: #DCDCDC;
        border-radius: 14px;
        padding: 8px 10px;
        box-shadow: 0 -2px 8px rgba(0,0,0,0.08);
    }

    .st-key-bottom_nav button {
        background-color: #FFFFFF;
        border: 1px solid #333333;
        border-radius: 25px;
        min-height: 36px;
        font-size: 14px;
    }

    /* 手機畫面避免水平捲動 */
    html, body {
        overflow-x: hidden;
    }

    </style>
    """, unsafe_allow_html=True)


def bottom_nav():
    """底部功能導覽列"""

    with st.container(key="bottom_nav"):
        col1, col2, col3 = st.columns(3)

        with col1:
            if st.button("餐廳", use_container_width=True):
                st.switch_page("app_pages/info.py")

        with col2:
            if st.button("評分", use_container_width=True):
                st.switch_page("app_pages/review.py")

        with col3:
            if st.button("骰子", use_container_width=True):
                st.switch_page("app_pages/dice.py")
