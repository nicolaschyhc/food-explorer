"""入口檔：只負責設定頁面清單，每個功能放在 app_pages/ 裡。"""
import streamlit as st

st.set_page_config(page_title="NTHU EAT", page_icon="🍜", layout="centered")

pg = st.navigation(
    [
        st.Page("home.py", title="首頁", icon="🏠", default=True),
        st.Page("app_pages/info.py", title="店家資訊", icon="🍜"),
        st.Page("app_pages/review.py", title="評分留言", icon="⭐"),
        st.Page("app_pages/dice.py", title="吃什麼骰子", icon="🎲"),
    ],
)
pg.run()
