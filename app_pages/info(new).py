"""成員 A：店家資訊頁（App 風格：主頁 / 搜尋結果 / 搜尋失敗）"""
import os

import pandas as pd
import streamlit as st

from utils import load_restaurants, map_link, show_map

try:
    st.set_page_config(page_title="NIHU EAT", page_icon="🍜", layout="centered")
except Exception:  # 多頁式 app 若主程式已呼叫過就略過
    pass

# ============ 可自行調整的設定 ============
HOT_SHOPS = ["漢城", "莫尼捲餅", "蘇記牛肉麵"]   # 「Hot」區的店名
FASTEST_SHOP = "一番快餐"                        # 「Fastest」區的店名
SAD_PANDA_IMG = "assets/sad_panda.png"           # 搜尋失敗的圖片（沒有就用 emoji）
CATEGORY_EMOJI = {"台式": "🍱", "美式": "🍟", "墨式": "🌮", "日式": "🍣",
                  "中式": "🥟", "麵食": "🍜", "飲料": "🧋"}
# 底部導覽列：(顯示文字, 頁面檔案路徑)。請改成你們實際的檔名
NAV_PAGES = [
    ("餐廳", "pages/1_餐廳資訊.py"),
    ("評分", "pages/2_評分.py"),
    ("骰子", "pages/3_骰子.py"),
]
MAX_BUDGET = 300
# =========================================

# ---------- 樣式 ----------
st.markdown(
    """
<style>
/* 隱藏預設側邊欄與頂欄，讓畫面像手機 App */
[data-testid="stSidebar"], [data-testid="stSidebarNav"],
[data-testid="collapsedControl"], header { display: none; }
.stApp { background: #FF8A65; }
.block-container { max-width: 430px; padding: 1.2rem 1.2rem 6rem 1.2rem; }
h1, h2, h3, p, label, span, div { color: #1a1a1a; }

/* 搜尋列：奶油色圓角 */
div[data-testid="stTextInput"] input {
    background: #FAF3C8; border-radius: 999px; border: none;
    padding: 0.7rem 1.1rem; color: #1a1a1a;
}
div[data-testid="stTextInput"] > div { border: none; background: transparent; }

/* 一般按鈕：深色膠囊（Hot / Fastest 標籤） */
.stButton > button {
    background: #2b2b2b; color: #fff; border: none;
    border-radius: 12px; padding: 0.25rem 0.9rem;
}
.stButton > button:hover { background: #444; color: #fff; }
.stButton > button p { color: #fff; }

/* 分類按鈕 */
[class*="st-key-cat_"] button {
    background: transparent; height: 5rem; font-size: 1.1rem;
}
[class*="st-key-cat_"] button p { color: #1a1a1a; font-size: 1.1rem; }
[class*="st-key-cat_"] button:hover { background: rgba(255,255,255,.25); }

/* 區塊標題 */
.sec-title { font-family: serif; font-size: 1.05rem; margin: 1.4rem 0 .4rem 0; }
.logo { font-family: "Brush Script MT", cursive; font-size: 2rem;
        font-weight: 900; line-height: 1; letter-spacing: 1px; }

/* 結果卡片：白色大圓角 */
[class*="st-key-card_"] {
    background: #fff; border-radius: 28px; padding: 1.2rem 1.4rem;
    margin-top: 1rem;
}
[class*="st-key-card_"] p { margin: 0.1rem 0; }
.card-name { font-size: 1.5rem; margin-bottom: .3rem; }

/* 找不到的提示框 */
.empty-box { background: #d9d9d9; border: 1px solid #000; border-radius: 6px;
             padding: .4rem 1rem; text-align: center; margin: 2rem auto 1rem;
             width: fit-content; }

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

df = load_restaurants()

# ---------- 狀態 ----------
st.session_state.setdefault("q", "")
st.session_state.setdefault("cat", None)
st.session_state.setdefault("budget", MAX_BUDGET)


def set_keyword(name: str):
    st.session_state["q"] = name


def set_category(cat: str):
    st.session_state["cat"] = cat


def reset_all():
    st.session_state["q"] = ""
    st.session_state["cat"] = None
    st.session_state["budget"] = MAX_BUDGET


def bottom_nav():
    with st.container(key="bottom_nav"):
        cols = st.columns(len(NAV_PAGES))
        for col, (label, path) in zip(cols, NAV_PAGES):
            with col:
                try:
                    st.page_link(path, label=label, use_container_width=True)
                except Exception:  # 檔案不存在時顯示為停用按鈕
                    st.button(label, key=f"nav_{label}", disabled=True,
                              use_container_width=True)


# ---------- 頂部：Logo + 搜尋列（每個畫面都有） ----------
st.markdown('<div class="logo">NIHU<br>EAT</div>', unsafe_allow_html=True)
st.text_input("search", key="q", placeholder="🔍  Search",
              label_visibility="collapsed")

is_searching = bool(
    st.session_state["q"].strip()
    or st.session_state["cat"]
    or st.session_state["budget"] < MAX_BUDGET
)

# =====================================================
#  畫面 1：主頁
# =====================================================
if not is_searching:
    # Categories
    st.markdown('<div class="sec-title">Categories</div>', unsafe_allow_html=True)
    cats = sorted(df["category"].dropna().unique())
    for row_start in range(0, len(cats), 3):
        cols = st.columns(3)
        for col, cat in zip(cols, cats[row_start:row_start + 3]):
            with col:
                st.button(f"{CATEGORY_EMOJI.get(cat, '🍽️')}\n{cat}",
                          key=f"cat_{cat}", on_click=set_category, args=(cat,),
                          use_container_width=True)

    # Hot
    st.markdown('<div class="sec-title">Hot</div>', unsafe_allow_html=True)
    hot = [n for n in HOT_SHOPS if n in set(df["name"])] or list(df["name"].head(3))
    cols = st.columns(len(hot))
    for col, name in zip(cols, hot):
        with col:
            st.button(name, key=f"hot_{name}", on_click=set_keyword, args=(name,),
                      use_container_width=True)

    # Budgets
    st.markdown('<div class="sec-title">Budgets</div>', unsafe_allow_html=True)
    st.slider("預算上限", 50, MAX_BUDGET, key="budget", step=10,
              label_visibility="collapsed")

    # Fastest
    st.markdown('<div class="sec-title">Fastest</div>', unsafe_allow_html=True)
    st.button(FASTEST_SHOP, key="fastest", on_click=set_keyword, args=(FASTEST_SHOP,))

# =====================================================
#  畫面 2 / 3：搜尋結果 或 搜尋失敗
# =====================================================
else:
    st.button("← 返回主頁", key="back", on_click=reset_all)

    # 預算滑桿與目前的類別篩選
    st.slider("預算上限（只要有品項在預算內就算）", 50, MAX_BUDGET,
              key="budget", step=10)
    if st.session_state["cat"]:
        st.caption(f"類別：{st.session_state['cat']}")

    # 套用篩選
    result = df[df["price_min"] <= st.session_state["budget"]]
    if st.session_state["cat"]:
        result = result[result["category"] == st.session_state["cat"]]
    kw = st.session_state["q"].strip()
    if kw:
        result = result[result["name"].str.contains(kw, regex=False)]

    if result.empty:
        # ---- 搜尋失敗 ----
        st.markdown('<div class="empty-box">找不到符合的項目</div>',
                    unsafe_allow_html=True)
        _, mid, _ = st.columns([1, 2, 1])
        with mid:
            if os.path.exists(SAD_PANDA_IMG):
                st.image(SAD_PANDA_IMG, use_container_width=True)
            else:
                st.markdown("<div style='font-size:7rem;text-align:center'>🐼</div>",
                            unsafe_allow_html=True)
    else:
        # ---- 搜尋結果 ----
        show_map(result)
        for i, (_, shop) in enumerate(result.iterrows()):
            with st.container(key=f"card_{i}"):
                st.markdown(f'<div class="card-name">{shop["name"]}</div>',
                            unsafe_allow_html=True)
                st.write(f"類別：{shop['category']}")
                st.write(f"價位：{shop['price_min']}-{shop['price_max']}")
                st.write(f"位置：{shop['area']} {shop['building']}")
                st.write(f"營業時間：{shop['hours']}")
                if pd.notna(shop["closed_days"]):
                    st.write("公休：週" + shop["closed_days"].replace(",", "、"))
                if pd.notna(shop["note"]):
                    st.write(f"備註：{shop['note']}")
                st.link_button(
                    "在Google地圖開啟",
                    map_link(shop["name"], f"{shop['area']} {shop['building']}"),
                )

bottom_nav()
