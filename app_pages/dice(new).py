"""成員 C：吃什麼骰子（App 風格，依條件隨機推薦）"""
import streamlit as st

from utils import load_restaurants, map_link

try:
    st.set_page_config(page_title="NTHU EAT", page_icon="🎲", layout="centered")
except Exception:  # 多頁式 app 若主程式已呼叫過就略過
    pass

# ============ 可自行調整的設定 ============
NAV_PAGES = [
    ("首頁", "app.py"),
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
[data-testid="stSidebar"], [data-testid="stSidebarNav"],
[data-testid="collapsedControl"], header { display: none; }
.stApp { background: #FF8A65; }
.block-container { max-width: 430px; padding: 1.2rem 1.2rem 6rem 1.2rem; }
h1, h2, h3, p, label, span, div { color: #1a1a1a; }
.logo { font-family: "Brush Script MT", cursive; font-size: 2rem;
        font-weight: 900; line-height: 1; letter-spacing: 1px; }
.tag { display: inline-block; background: #2b2b2b; color: #fff !important;
       border-radius: 10px; padding: .2rem .7rem; margin: .6rem 0 1rem 0;
       font-family: serif; font-size: 1.1rem; }

/* 白色大卡片 */
.st-key-dice_card { background: #fff; border-radius: 6px; padding: 1.2rem 1.4rem; }

/* 輸入元件：灰色底 */
div[data-baseweb="select"] > div { background: #d9d9d9 !important; color: #1a1a1a !important; }

/* Roll 按鈕：奶油色膠囊 */
.st-key-roll button {
    background: #FAF3C8; color: #1a1a1a; border: 1px solid #1a1a1a;
    border-radius: 999px; padding: .2rem 1.4rem;
}
.st-key-roll button p { color: #1a1a1a; }

/* 結果：灰色框 + 資訊列 */
.result-box { background: #d9d9d9; border: 1px solid #1a1a1a; border-radius: 6px;
              padding: .35rem .7rem; margin-top: 1.2rem; }
.result-info { margin: .3rem 0 1rem .3rem; font-size: .95rem; }

/* Google 地圖按鈕：深色 */
.st-key-dice_card a[data-testid="stBaseLinkButton-secondary"],
.st-key-dice_card a { background: #2b2b2b; color: #fff !important; border: none;
                      border-radius: 10px; }
.st-key-dice_card a p { color: #fff !important; }

/* 底部導覽列 */
.st-key-bottom_nav {
    position: fixed; bottom: 0; left: 50%; transform: translateX(-50%);
    width: 100%; max-width: 430px; background: #d9d9d9;
    border-radius: 18px 18px 0 0; padding: .6rem .6rem; z-index: 999;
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
st.session_state.setdefault("dice_shop_id", None)  # 記住骰到的店，頁面重跑也不會消失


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


# ---------- 頂部 ----------
st.markdown('<div class="logo">NIHU<br>EAT</div>', unsafe_allow_html=True)
st.markdown('<div class="tag">No Idea?</div>', unsafe_allow_html=True)

# ---------- 白色卡片：條件 + 結果 ----------
with st.container(key="dice_card"):
    categories = st.multiselect(
        "店家類別(不選=全部)",
        sorted(df["category"].dropna().unique()),
        placeholder="Choose options",
    )
    max_price = st.slider("預算上限", 50, MAX_BUDGET, MAX_BUDGET, step=10)

    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        rolled = st.button("↳  Roll", key="roll", use_container_width=True)

    # 擲骰子
    if rolled:
        pool = df[df["price_min"] <= max_price]
        if categories:
            pool = pool[pool["category"].isin(categories)]
        if pool.empty:
            st.session_state["dice_shop_id"] = None
            st.warning("沒有符合條件的店，放寬一點條件試試看")
        else:
            st.session_state["dice_shop_id"] = pool.sample(1).iloc[0]["shop_id"]

    # 顯示結果
    shop_id = st.session_state["dice_shop_id"]
    if shop_id is not None:
        match = df[df["shop_id"] == shop_id]
        if not match.empty:
            shop = match.iloc[0]
            st.markdown(
                f'<div class="result-box">今天我想來點：{shop["name"]}</div>'
                f'<div class="result-info">{shop["category"]}｜'
                f'{shop["price_min"]}-{shop["price_max"]}｜'
                f'{shop["area"]} {shop["building"]}</div>',
                unsafe_allow_html=True,
            )

            # 用 st.map 而不是 folium：地圖被操作時頁面會重跑，結果才不會消失
            loc = match.dropna(subset=["lat", "lon"])
            if not loc.empty:
                st.map(loc)

            st.link_button(
                "在Google地圖開啟",
                map_link(shop["name"], f"{shop['area']} {shop['building']}"),
            )

bottom_nav()
