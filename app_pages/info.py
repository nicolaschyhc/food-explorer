"""店家資訊頁：搜尋 / 標籤（可橫向滑動）/ 熱門 / 預算 / 最快 → 搜尋結果"""
import pandas as pd
import streamlit as st

from review_store import load_reviews
from ui import asset, bottom_nav, header, section, set_page_style
from utils import (
    all_tags, filter_by_tags, format_closed_days, format_hours, is_open_now,
    load_restaurants, location_text, map_link, show_map, split_tags,
)

# ============ 可自行調整 ============
ICONS: dict[str, str] = {
    # 截圖裡看到的標籤
    "便當": "🍱",
    "南洋": "🍛",
    "台式": "🧋",
    "小吃": "🥟",
    "西式": "🍝",
    "鍋物": "🍲",
    "韓式": "🥘",
    "飯類": "🍚",
    "日式": "🍣",
    "早餐": "🥪",
    "素食": "🥗",
    "自助餐": "🍽️",
    "飲料甜點": "🍰",
    "麵類": "🍜",
    # 先前就有的
    "速食": "🍟",
    "捲餅": "🌮",
    # 可能存在的其他標籤（沒有就不會用到）
    "飲料": "🥤",
    "甜點": "🧁",
    "咖啡": "☕",
    "炸物": "🍗",
    "燒烤": "🍢",
    "漢堡": "🍔",
    "披薩": "🍕",
    "宵夜": "🌙",
    "冰品": "🍧",
}
DEFAULT_ICON: str = "🍴"
FASTEST_SHOP: str = "一番快餐"
# ====================================

REQUIRED_COLUMNS: list[str] = [
    "shop_id", "name", "tags", "price_min", "price_max", "hours", "closed_days",
]

set_page_style()
header("Search")

# 本頁樣式：標籤列橫向滑動、按鈕字體加粗、深色按鈕文字用白色
st.markdown("""
<style>
.st-key-tagrow [data-testid="stHorizontalBlock"]{
    flex-wrap: nowrap !important; overflow-x: auto; gap: .5rem; padding-bottom: .4rem;
}
.st-key-tagrow [data-testid="stColumn"],
.st-key-tagrow [data-testid="column"]{
    flex: 0 0 auto !important; width: auto !important; min-width: 0 !important;
}
.st-key-tagrow button{ white-space: nowrap; }

.stButton button, .stButton button p,
.stLinkButton a, .stLinkButton a p,
.stFormSubmitButton button, .stFormSubmitButton button p{
    font-weight: 700 !important;
}
button[kind="primary"], button[kind="primary"] p,
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] p{
    background: #111 !important; color: #fff !important; font-weight: 700 !important;
}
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
    reviews = pd.DataFrame(columns=["shop_id"])
    st.warning("評論暫時讀取失敗，「Hot」會先顯示預設店家。")

# --- 狀態 ---
st.session_state.setdefault("q", "")
st.session_state.setdefault("cat", None)
st.session_state.setdefault("budget", 300)
st.session_state.setdefault("only_open", False)
st.session_state.setdefault("show_all", False)


def set_q(value: str) -> None:
    st.session_state["q"] = value


def toggle_cat(value: str) -> None:
    # 再按一次已選的標籤就取消
    st.session_state["cat"] = None if st.session_state["cat"] == value else value


def show_all() -> None:
    st.session_state["show_all"] = True


def reset_all() -> None:
    st.session_state["q"] = ""
    st.session_state["cat"] = None
    st.session_state["budget"] = 300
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
    or st.session_state["budget"] < 300
    or st.session_state["only_open"]
    or st.session_state["show_all"]
)

if results_mode:
    st.button("← 返回", key="back", on_click=reset_all)
else:
    # ---------- Hot：評論最多的三間店 ----------
    section("Hot")
    id_to_name = dict(zip(df["shop_id"], df["name"]))
    hot = [id_to_name[i] for i in reviews["shop_id"].value_counts().index
           if i in id_to_name][:3] or [str(n) for n in df["name"][:3]]
    with st.container(key="hot"):
        for col, name in zip(st.columns(len(hot)), hot):
            with col:
                st.button(name, key=f"hot_{name}", on_click=set_q,
                          args=(name,), use_container_width=True)
    st.button("看全部店家", key="show_all_btn", on_click=show_all,
              use_container_width=True)

# ---------- Budgets ----------
section("Budgets（預算上限）")
st.slider("預算上限", 50, 300, step=10, key="budget", label_visibility="collapsed")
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
    # ---------- 套用篩選 ----------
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
        st.caption(f"共 {len(result)} 間店")
        try:
            show_map(result, height=250)
        except Exception:
            st.warning("地圖暫時無法顯示，下方店家列表仍可使用。")

        for i, (_, shop) in enumerate(result.iterrows()):
            with st.container(key=f"card_shop_{i}"):
                try:
                    badge = {True: "🟢 營業中", False: "🔴 休息中"}.get(is_open_now(shop), "")
                    st.subheader(f"{shop['name']}　{badge}")
                    lines = [
                        f"類別：{' / '.join(split_tags(shop['tags']))}",
                        f"價位：{shop['price_min']}-{shop['price_max']}",
                        f"位置：{location_text(shop)}",
                        f"營業時間：{format_hours(shop['hours'])}",
                    ]
                    closed = format_closed_days(shop["closed_days"])
                    if closed:
                        lines.append(f"公休：{closed}")
                    if str(shop.get("note", "")) not in ("", "nan", "None"):
                        lines.append(f"備註：{shop['note']}")
                    st.markdown("  \n".join(lines))
                    st.link_button("在Google地圖開啟",
                                   map_link(shop["name"], location_text(shop)))
                except Exception:
                    st.warning(f"「{shop.get('name', '這間店')}」的資料格式有誤，已略過顯示。")

bottom_nav()