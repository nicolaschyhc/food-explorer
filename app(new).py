
"""入口檔：設定頁面清單"""

import streamlit as st

st.set_page_config(
    page_title="NTHU EAT",
    page_icon="🍜",
    layout="centered",
    initial_sidebar_state="collapsed"
)

pg = st.navigation([
    st.Page("app_pages/home.py", title="首頁", default=True),
    st.Page("app_pages/info.py", title="餐廳資訊"),
    st.Page("app_pages/review.py", title="評分留言"),
    st.Page("app_pages/dice.py", title="吃什麼骰子"),
])

pg.run()
