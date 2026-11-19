"""三個頁面共用的函式：讀資料、存評論、產生地圖連結。"""
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import streamlit as st
from streamlit_gsheets import GSheetsConnection

DATA_DIR = Path(__file__).parent / "data"
RESTAURANTS_CSV = DATA_DIR / "restaurants.csv"
REVIEWS_CSV = DATA_DIR / "reviews.csv"
REVIEW_COLUMNS = ["shop_id", "nickname", "score", "comment", "time"]


def load_restaurants():
    """從 Google 試算表讀取店家資料，每 10 分鐘重新讀取一次。"""
    conn = st.connection("gsheets", type=GSheetsConnection)
    df = conn.read(ttl=600)
    df = df.dropna(subset=["shop_id"])
    return df.astype({"shop_id": int})


def load_reviews():
    """讀取評論；檔案還不存在時回傳空表格。"""
    if not REVIEWS_CSV.exists():
        return pd.DataFrame(columns=REVIEW_COLUMNS)
    return pd.read_csv(REVIEWS_CSV, encoding="utf-8-sig")


def save_review(shop_id, nickname, score, comment):
    """新增一筆評論。注意：部署到雲端後，本機檔案可能會被重置。"""
    new_row = pd.DataFrame([{
        "shop_id": shop_id,
        "nickname": nickname,
        "score": score,
        "comment": comment,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }])
    reviews = load_reviews()
    if not reviews.empty:
        new_row = pd.concat([reviews, new_row], ignore_index=True)
    new_row.to_csv(REVIEWS_CSV, index=False, encoding="utf-8-sig")


def map_link(name, location=""):
    """產生 Google 地圖搜尋連結，不需要 API。"""
    return "https://www.google.com/maps/search/?api=1&query=" + quote(f"{name} {location}")


def show_map(df):
    """在頁面上畫地圖。有安裝 folium 就用可點擊的版本，否則退回 st.map。"""
    df = df.dropna(subset=["lat", "lon"])  # 沒填座標的店不畫，避免出錯
    if df.empty:
        st.info("這些店還沒有座標資料")
        return

    try:
        import folium
        from streamlit_folium import st_folium
    except ImportError:
        st.map(df)  # 沒裝 folium 時的備案
        return

    m = folium.Map(
        location=[df["lat"].mean(), df["lon"].mean()],
        zoom_start=16,
    )
    for _, shop in df.iterrows():
        folium.Marker(
            [shop["lat"], shop["lon"]],
            popup=shop["name"],
            tooltip=shop["name"],
        ).add_to(m)
    st_folium(m, width=700, height=400)


def split_tags(value):
    """把 '台式;便當' 拆成 ['台式', '便當']；空白格回傳空串列。"""
    if pd.isna(value):
        return []
    return [t.strip() for t in str(value).split(";") if t.strip()]


def all_tags(df):
    """收集所有店家出現過的標籤（不重複、排序）。"""
    return sorted({t for v in df["tags"] for t in split_tags(v)})


def filter_by_tags(df, selected):
    """符合任一個被選取的標籤就保留；什麼都沒選 = 不篩選。"""
    if not selected:
        return df
    mask = df["tags"].apply(lambda v: any(t in selected for t in split_tags(v)))
    return df[mask]


def location_text(shop):
    """有地址就用地址，沒有就用「區域 + 建築」。"""
    address = shop.get("address")
    if pd.notna(address):
        return address
    parts = [shop.get("area"), shop.get("building")]
    return " ".join(str(p) for p in parts if pd.notna(p))