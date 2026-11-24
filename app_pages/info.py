"""店家資訊頁：搜尋 / 標籤（可橫向滑動）/ 熱門（跑馬燈）/ 預算（需確認）/ 最快 → 搜尋結果"""
import pandas as pd
import streamlit as st

from places_api import show_google_info
from review_store import load_reviews
from ui import asset, bottom_nav, header, section, set_page_style
from utils import (
    all_tags, filter_by_tags, format_closed_days, format_hours, is_open_now,
    load_restaurants, location_text, map_link, price_text, show_map, split_tags,
)

# ============ 可自行調整 ============
ICONS: dict[str, str] = {
    "便當": "🍱", "南洋": "🍛", "台式": "🧋", "小吃": "🥟", "西式": "🍝",
    "鍋物": "🍲", "韓式": "🥘", "飯類": "🍚", "日式": "🍣", "早餐": "🥪",
    "素食": "🥗", "自助餐": "🍽️", "飲料甜點": "🍰", "麵類": "🍜",
    "速食": "🍟", "捲餅": "🌮", "飲料": "🥤", "甜點": "🧁", "咖啡": "☕",
    "炸物": "🍗", "燒烤": "🍢", "漢堡": "🍔", "披薩": "🍕", "宵夜": "🌙",
    "冰品": "🍧",
}
DEFAULT_ICON: str = "🍴"
FASTEST_SHOP: str = "一番快餐"
HOT_MIN_REVIEWS: int = 3      # Hot：至少幾則評論才列入
HOT_MAX_SHOPS: int = 8        # Hot：最多幾間
MARQUEE_SECONDS: int = 20     # 跑馬燈跑完一輪的秒數（越大越慢）
BUDGET_MAX: int = 300         # 預算滑桿最大值（= 不限制）
# ====================================

REQUIRED_COLUMNS: list[str] = [
    "shop_id", "name", "tags", "price_min", "price_max", "hours", "closed_days",
]

set_page_style()
header("Search", show_home=False)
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

# 本頁樣式：標籤列橫向滑動、按鈕加粗、深色按鈕白字、Hot 跑馬燈、店家卡片
st.markdown(f"""
<style>
.st-key-tagrow [data-testid="stHorizontalBlock"]{{
    flex-wrap: nowrap !important; overflow-x: auto; gap: .5rem; padding-bottom: .4rem;
}}
.st-key-tagrow [data-testid="stColumn"],
.st-key-tagrow [data-testid="column"]{{
    flex: 0 0 auto !important; width: auto !important; min-width: 0 !important;
}}
.st-key-tagrow button{{ white-space: nowrap; }}

.stButton button, .stButton button p,
.stLinkButton a, .stLinkButton a p,
.stFormSubmitButton button, .stFormSubmitButton button p{{
    font-weight: 700 !important;
}}
button[kind="primary"], button[kind="primary"] p,
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] p{{
    background: #111 !important; color: #fff !important; font-weight: 700 !important;
}}

/* Hot 跑馬燈：由右向左；滑鼠移上去暫停，方便點擊 */
.st-key-hot{{ overflow: hidden !important; }}
.st-key-hot [data-testid="stHorizontalBlock"]{{
    flex-wrap: nowrap !important;
    width: max-content !important;
    min-width: max-content !important;
    gap: .6rem;
    animation: hot-marquee {MARQUEE_SECONDS}s linear infinite !important;
    animation-delay: -{MARQUEE_SECONDS // 2}s !important;
}}
.st-key-hot:hover [data-testid="stHorizontalBlock"]{{ animation-play-state: paused !important; }}
.st-key-hot [data-testid="stColumn"],
.st-key-hot [data-testid="column"]{{
    flex: 0 0 auto !important; width: auto !important; min-width: 0 !important;
}}
.st-key-hot button{{ white-space: nowrap; }}
@keyframes hot-marquee{{
    from{{ transform: translateX(100vw); }}
    to{{ transform: translateX(-100%); }}
.stButton button:not([kind="primary"]),
.stLinkButton a{{
    border: 2px solid #111 !important;
}}
}}
</style>
""", unsafe_allow_html=True)


# ---------- 安全讀取資料 ----------
def stop_page(message: str, level: str = "error") -> None:
    """顯示友善提示並停止本頁，但保留底部導覽。"""
    getattr(st, level)(message)
    bottom_nav()
    st.stop()


def safe_tags(data: pd.DataFrame) -> list[str]:
    try:
        return list(all_tags(data))
    except Exception:
        st.warning("標籤暫時讀取失敗，仍可使用搜尋功能。")
        return []


def hot_shops(shops: pd.DataFrame, review_df: pd.DataFrame) -> list[str]:
    """Hot：評論數 >= HOT_MIN_REVIEWS，先比平均分數、再比評論數，最多 HOT_MAX_SHOPS 間。
    沒有任何店符合時，退回顯示清單最前面的幾間店。"""
    fallback = [str(n) for n in shops["name"].head(min(3, HOT_MAX_SHOPS))]
    try:
        if review_df.empty or "score" not in review_df.columns:
            return fallback
        data = review_df.copy()
        data["score"] = pd.to_numeric(data["score"], errors="coerce")
        data = data.dropna(subset=["shop_id", "score"])
        stats = data.groupby("shop_id")["score"].agg(avg="mean", n="count").reset_index()
        stats = stats[stats["n"] >= HOT_MIN_REVIEWS]
        stats = stats.sort_values(["avg", "n"], ascending=[False, False])
        id_to_name = dict(zip(shops["shop_id"], shops["name"]))
        names = [str(id_to_name[i]) for i in stats["shop_id"] if i in id_to_name]
        return names[:HOT_MAX_SHOPS] or fallback
    except Exception:
        return fallback


try:
    df = load_restaurants()
except Exception:
    df = None

if df is None:
    stop_page("暫時讀不到店家資料，請檢查網路連線後重新整理頁面。")
if df.empty:
    stop_page("目前還沒有店家資料，請稍後再試。", level="info")

missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
if missing:
    stop_page(f"店家資料缺少欄位：{'、'.join(missing)}，請聯絡組員確認試算表。")

try:
    reviews = load_reviews()
    if "shop_id" not in reviews.columns:
        raise ValueError("missing shop_id")
except Exception:
    reviews = pd.DataFrame(columns=["shop_id", "score"])
    st.warning("評論暫時讀取失敗，「Hot」會先顯示預設店家。")

# --- 狀態 ---
# budget_pending：滑桿目前的位置（還沒確定）；budget：已確認、真正用來搜尋的預算
st.session_state.setdefault("q", "")
st.session_state.setdefault("cat", None)
st.session_state.setdefault("budget", BUDGET_MAX)
st.session_state.setdefault("budget_pending", st.session_state["budget"])
st.session_state.setdefault("only_open", False)
st.session_state.setdefault("show_all", False)


def set_q(value: str) -> None:
    st.session_state["q"] = value


def toggle_cat(value: str) -> None:
    # 再按一次已選的標籤就取消
    st.session_state["cat"] = None if st.session_state["cat"] == value else value


def show_all() -> None:
    st.session_state["show_all"] = True


def confirm_budget() -> None:
    st.session_state["budget"] = st.session_state["budget_pending"]


def cancel_budget() -> None:
    st.session_state["budget_pending"] = st.session_state["budget"]


def reset_all() -> None:
    st.session_state["q"] = ""
    st.session_state["cat"] = None
    st.session_state["budget"] = BUDGET_MAX
    st.session_state["budget_pending"] = BUDGET_MAX
    st.session_state["only_open"] = False
    st.session_state["show_all"] = False


st.text_input("搜尋", key="q", placeholder="🔍  Search", label_visibility="collapsed")

keyword: str = str(st.session_state["q"]).strip()

# ---------- 標籤列（搜尋框下方，可左右滑動）----------
tags = safe_tags(df)
if tags:
    with st.container(key="tagrow"):
        for col, tag in zip(st.columns(len(tags)), tags):
            with col:
                st.button(
                    f"{ICONS.get(tag, DEFAULT_ICON)} {tag}",
                    key=f"cat_{tag}",
                    on_click=toggle_cat,
                    args=(tag,),
                    type="primary" if st.session_state["cat"] == tag else "secondary",
                )

cat = st.session_state["cat"]
results_mode: bool = (
    bool(keyword)
    or cat is not None
    or st.session_state["budget"] < BUDGET_MAX
    or st.session_state["only_open"]
    or st.session_state["show_all"]
)

if results_mode:
    st.button("← 返回", key="back", on_click=reset_all)
else:
    # ---------- Hot：跑馬燈（右 → 左），每間店仍可點擊 ----------
    section("Hot")
    hot = hot_shops(df, reviews)
    with st.container(key="hot"):
        for col, name in zip(st.columns(len(hot)), hot):
            with col:
                st.button(name, key=f"hot_{name}", on_click=set_q, args=(name,))
    st.button("看全部店家", key="show_all_btn", on_click=show_all,
              use_container_width=True)

# ---------- Budgets：拉完要按「確定」才套用 ----------
section("Budgets（預算上限）")
st.slider("預算上限", 50, BUDGET_MAX, step=10, key="budget_pending",
          label_visibility="collapsed")
if st.session_state["budget_pending"] != st.session_state["budget"]:
    st.info(f"是否確定預算上限為 {st.session_state['budget_pending']} 元？")
    ok_col, cancel_col = st.columns(2)
    with ok_col:
        st.button("確定", key="budget_ok", on_click=confirm_budget,
                  type="primary", use_container_width=True)
    with cancel_col:
        st.button("取消", key="budget_cancel", on_click=cancel_budget,
                  use_container_width=True)

st.toggle("只看現在營業中", key="only_open")

if not results_mode:
    section("Fastest")
    left, right = st.columns(2)
    with left:
        with st.container(key="fast"):
            st.button(FASTEST_SHOP, key="fast_btn", on_click=set_q, args=(FASTEST_SHOP,))
    with right:
        img = asset("fastest.png")
        if img:
            st.image(img, use_container_width=True)
else:
    # ---------- 套用篩選（預算用「已確認」的值）----------
    try:
        # 價格缺漏的店不要被濾掉
        price_min = pd.to_numeric(df["price_min"], errors="coerce")
        result = df[price_min.isna() | (price_min <= st.session_state["budget"])]
        if cat:
            result = filter_by_tags(result, [cat])
        if keyword:
            # 店名、標籤、地區、建築物都能搜，不分大小寫
            search_cols = [c for c in ("name", "tags", "area", "building") if c in result.columns]
            hay = result[search_cols].fillna("").astype(str).agg(" ".join, axis=1)
            result = result[hay.str.contains(keyword, case=False, regex=False)]
        if st.session_state["only_open"] and not result.empty:
            result = result[result.apply(lambda s: is_open_now(s) is True, axis=1)]
    except Exception:
        st.error("篩選時發生問題，請按「← 返回」後重新操作。")
        bottom_nav()
        st.stop()

    if result.empty:
        st.markdown('<div class="notfound">找不到符合的項目</div>', unsafe_allow_html=True)
        img = asset("sad_panda.png")
        if img:
            _, mid, _ = st.columns([1, 1, 1])
            with mid:
                st.image(img, use_container_width=True)
        else:
            st.markdown("<div style='font-size:5rem;text-align:center'>🐼</div>",
                        unsafe_allow_html=True)
    else:
        unknown = int(pd.to_numeric(result["price_min"], errors="coerce").isna().sum())
        note = f"，其中 {unknown} 間價格未提供（不受預算篩選）" if unknown else ""
        st.caption(f"共 {len(result)} 間店{note}")

        # 每張卡片都有自己的小地圖；店太多時會變慢，所以超過上限就只顯示前幾間
        MAX_CARDS: int = 20
        if len(result) > MAX_CARDS:
            st.info(f"符合的店家較多，先顯示前 {MAX_CARDS} 間，可再用標籤或關鍵字縮小範圍。")
        for i, (_, shop) in enumerate(result.head(MAX_CARDS).iterrows()):
            with st.container(key=f"card_shop_{i}"):
                try:
                    badge = {True: "🟢 營業中", False: "🔴 休息中"}.get(is_open_now(shop), "")
                    st.subheader(f"{shop['name']}　{badge}")
                    lines = [
                        f"類別：{' / '.join(split_tags(shop['tags']))}",
                        f"價位：{price_text(shop)}",
                        f"位置：{location_text(shop)}",
                        f"營業時間：{format_hours(shop['hours'])}",
                    ]
                    closed = format_closed_days(shop["closed_days"])
                    if closed:
                        lines.append(f"公休：{closed}")
                    if str(shop.get("note", "")) not in ("", "nan", "None"):
                        lines.append(f"備註：{shop['note']}")
                    st.markdown("  \n".join(lines))
                except Exception:
                    st.warning(f"「{shop.get('name', '這間店')}」的資料格式有誤，部分資訊無法顯示。")

                # 卡片內的小地圖（只畫這間店）
                try:
                    one = result[result["shop_id"] == shop["shop_id"]]
                    if one[["lat", "lon"]].dropna().empty:
                        st.caption("這間店還沒有地圖座標")
                    else:
                        show_map(one, height=200)
                except Exception:
                    st.caption("地圖暫時無法顯示")

                # Google 即時資訊：只有填了 place_id 的店才顯示開關
                place_id = shop.get("place_id")
                if pd.notna(place_id) and str(place_id).strip():
                    if st.toggle("顯示 Google 即時資訊", key=f"google_{shop['shop_id']}"):
                        show_google_info(str(place_id).strip())

                try:
                    st.link_button("在Google地圖開啟",
                                   map_link(shop["name"], location_text(shop)))
                except Exception:
                    st.caption("無法產生 Google 地圖連結")

bottom_nav()