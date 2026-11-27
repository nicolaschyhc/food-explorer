"""評論的儲存層。

有設定 Google 服務帳戶 → 評論存在雲端 Google 試算表。
沒設定                 → 沿用原本的本機 CSV（utils.py 的做法），程式照常運作。

對外只有兩個函式，名稱、參數、回傳格式都和 utils.py 的 load_reviews / save_review 一樣，
所以其他程式只要把 import 換成這個檔案即可，不用改任何邏輯。

Flask 版的變動：
- 金鑰改用 config.py 讀（.env 或 .streamlit/secrets.toml，跟 Streamlit 版共用）
- @st.cache_resource / @st.cache_data 改成下面自己寫的 _state 快取
- 讀取失敗時，原本用 st.error 顯示；現在改成記在 last_error()，讓頁面自己決定怎麼顯示
"""
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

import config
import utils  # 原本的 CSV 版本，沒設定雲端時當作備援

REVIEW_COLUMNS = ["shop_id", "nickname", "score", "comment", "time"]
WORKSHEET_NAME = "reviews"        # 試算表裡放評論的「工作表（分頁）」名稱
CACHE_SECONDS = 30                # 讀取結果快取 30 秒，避免每次操作都呼叫 Google
TAIWAN_TZ = timezone(timedelta(hours=8))


_state = {"worksheet": None, "df": None, "time": 0, "error": None}


def _cloud_settings():
    """回傳 (服務帳戶金鑰字典, 評論試算表網址)；設定不完整就回傳 None。"""
    credentials = config.service_account()
    url = config.reviews_sheet_url()
    if not credentials or credentials.get("type") != "service_account" or not url:
        return None
    return credentials, url


def _worksheet():
    """連上試算表裡的 reviews 分頁。連線物件會被保留，不用每次重新登入。"""
    if _state["worksheet"] is None:
        import gspread

        credentials, url = _cloud_settings()
        client = gspread.service_account_from_dict(credentials)
        _state["worksheet"] = client.open_by_url(url).worksheet(WORKSHEET_NAME)
    return _state["worksheet"]


def _read_cloud():
    """把 reviews 分頁讀成表格，欄位與資料型態和 CSV 版一致。30 秒內直接用上次的結果。"""
    if _state["df"] is not None and time.time() - _state["time"] < CACHE_SECONDS:
        return _state["df"].copy()
    rows = _worksheet().get_all_values()
    if not rows or rows[0][: len(REVIEW_COLUMNS)] != REVIEW_COLUMNS:
        raise ValueError(
            f"「{WORKSHEET_NAME}」分頁的第一列必須依序是：{', '.join(REVIEW_COLUMNS)}"
        )
    df = pd.DataFrame(rows[1:], columns=rows[0])[REVIEW_COLUMNS]
    df["shop_id"] = pd.to_numeric(df["shop_id"], errors="coerce")
    df["score"] = pd.to_numeric(df["score"], errors="coerce")
    df = df.dropna(subset=["shop_id", "score"])  # 空白列或被手動改壞的列直接略過
    df = df.astype({"shop_id": int, "score": int}).reset_index(drop=True)
    _state["df"], _state["time"] = df, time.time()
    return df.copy()


def last_error():
    """最近一次讀取雲端評論失敗的原因；沒有失敗回傳 None。"""
    return _state["error"]


def load_reviews():
    """讀取全部評論（舊的在前、新的在後，和 CSV 版相同）。"""
    if _cloud_settings() is None:
        return utils.load_reviews()
    try:
        df = _read_cloud()
        _state["error"] = None
        return df
    except Exception as error:  # 網路、權限、欄位錯誤都不讓整個頁面當掉
        _state["error"] = f"暫時讀不到雲端評論：{error}"
        return pd.DataFrame(columns=REVIEW_COLUMNS)


def save_review(shop_id, nickname, score, comment):
    """新增一筆評論。失敗時丟出例外，由呼叫端決定怎麼告訴使用者。"""
    if _cloud_settings() is None:
        return utils.save_review(shop_id, nickname, score, comment)
    row = [
        int(shop_id),
        str(nickname),
        int(score),
        str(comment),
        datetime.now(TAIWAN_TZ).strftime("%Y-%m-%d %H:%M"),
    ]
    # RAW = 照原樣存成文字，不讓 Google 把內容當公式（例如留言寫 =1+1）或自動改日期格式
    _worksheet().append_row(row, value_input_option="RAW")
    _state["df"] = None  # 清掉快取，這位使用者馬上就看得到自己剛送出的評論