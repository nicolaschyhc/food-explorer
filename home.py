"""首頁：Welcome + 三個功能按鈕"""
import streamlit as st

from ui import asset, header, set_page_style

set_page_style()
header(show_home=False)

# 本頁樣式：三個功能按鈕用粗體字（跟其他頁的按鈕一致）
st.markdown("""
<style>
.st-key-home_info button, .st-key-home_review button, .st-key-home_dice button,
.st-key-home_info button p, .st-key-home_review button p, .st-key-home_dice button p{
    font-weight: 700 !important;
}
</style>
""", unsafe_allow_html=True)

st.markdown('<div class="welcome">Welcome to<br>NTHU EAT !</div>',
            unsafe_allow_html=True)

# 吉祥物（找不到圖片就用 emoji）
left, right = st.columns(2)
for col, filename, emoji in ((left, "mascot.png", "🐷"), (right, "panda.png", "🐼")):
    with col:
        img = asset(filename)
        if img:
            st.image(img, width=130)
        else:
            st.markdown(f"<div style='font-size:4.5rem;text-align:center'>{emoji}</div>",
                        unsafe_allow_html=True)

st.write("")
st.write("")

_, mid, _ = st.columns([1, 3, 1])
with mid:
    if st.button("餐廳資訊", key="home_info", use_container_width=True):
        st.switch_page("app_pages/info.py")
    if st.button("評分留言", key="home_review", use_container_width=True):
        st.switch_page("app_pages/review.py")
    if st.button("吃什麼骰子", key="home_dice", use_container_width=True):
        st.switch_page("app_pages/dice.py")
