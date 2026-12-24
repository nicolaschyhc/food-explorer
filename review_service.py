"""商業邏輯層：搜尋、評論驗證、防洗版。
這個檔案不放任何畫面指令（沒有 st.write、st.button 之類），
評論讀寫交給 review_store.py（SQLite 資料庫），所以可以不開網頁、直接用 Python 測試。"""
import threading
import time

import pandas as pd

"""11/21 改成存在GS後位置更動；12/03 review_store 改成 SQLite，這裡的用法不變"""
from i18n import t   # 多國語言：給使用者看的訊息用 t() 翻譯（不在網頁請求裡時回傳中文）
from review_store import load_reviews, save_review
from utils import load_restaurants

ID_COL = "shop_id"  # 店家代號在店家資料與評論資料裡的欄位名稱

# ---------- 防洗版：每個使用者（session）每分鐘 5 則，全站每分鐘 30 則 ----------
SESSION_LIMIT, GLOBAL_LIMIT, WINDOW = 5, 30, 60
_recent = {}                    # {代號: [最近動作的時間戳記, ...]}
_lock = threading.Lock()        # 保護 _recent，避免多人同時操作時資料錯亂
# 12/03：原本這裡還有一個 _write_lock，用來避免兩人同時寫 CSV 互相蓋掉。
# 改用 SQLite 後，資料庫自己會排隊處理同時寫入（見 review_store.py 的「交易」說明），所以拿掉了。


def _fresh(key, now):
    """回傳 key 在 WINDOW 秒內的紀錄。"""
    return [t for t in _recent.get(key, []) if now - t < WINDOW]


def too_many(session_key):
    """個人或全站任一超過上限就回傳 True（並且不記錄這次動作）。"""
    session_key = session_key or "__anonymous__"
    with _lock:
        now = time.time()
        if len(_recent) > 1000:  # 紀錄太多時，清掉已沒有近期動作的代號，避免記憶體無限成長
            for k in [k for k in _recent if not _fresh(k, now)]:
                del _recent[k]
        mine = _fresh(session_key, now)
        everyone = _fresh("__global__", now)
        if len(mine) >= SESSION_LIMIT or len(everyone) >= GLOBAL_LIMIT:
            _recent[session_key], _recent["__global__"] = mine, everyone
            return True
        mine.append(now)       # 兩邊都沒超過，才同時記一次
        everyone.append(now)
        _recent[session_key], _recent["__global__"] = mine, everyone
        return False


# ---------- 搜尋 ----------
def search(keyword):
    """在所有文字欄位中搜尋關鍵字；關鍵字空白時回傳全部店家。"""
    df = load_restaurants()
    keyword = str(keyword).strip()[:50]
    if not keyword:
        return df
    # 只挑非數字欄位（店名、類別、地點…）。不用 select_dtypes("object")，
    # 因為 pandas 3 的文字欄位型態改叫 str，舊寫法已被標示為將來會失效。
    text_cols = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    if not text_cols:
        return df.iloc[0:0]
    mask = df[text_cols].apply(
        lambda col: col.fillna("").astype(str).str.contains(keyword, case=False, regex=False)
    ).any(axis=1)
    return df[mask]


# ---------- 一次查出多家餐廳的評論統計與最新評論 ----------
def comment_data(ids):
    """回傳 ({店代號: (平均分, 則數)}, {店代號: [最新 5 則評論]})。"""
    if not ids:
        return {}, {}
    reviews = load_reviews()
    reviews = reviews[reviews[ID_COL].isin(ids)].copy()
    if reviews.empty:
        return {}, {}
    reviews["score"] = pd.to_numeric(reviews["score"], errors="coerce")
    stats, recent = {}, {}
    for sid, group in reviews.groupby(ID_COL):
        stats[sid] = (round(group["score"].mean(), 1), len(group))
        recent[sid] = group.tail(5).iloc[::-1].to_dict("records")  # 最新的排最前面
    return stats, recent


def search_with_comments(keyword):
    """回傳 (餐廳清單，每家附上評分與評論；全部餐廳數)。"""
    results = search(keyword).to_dict("records")  # 轉成新的 dict，不會改到快取
    stats, recent = comment_data([r[ID_COL] for r in results])
    for r in results:
        r["avg"], r["count"] = stats.get(r[ID_COL], (None, 0))
        r["comments"] = recent.get(r[ID_COL], [])
    return results, len(load_restaurants())


# ---------- 新增評論 ----------
def add_comment(rid, nickname, rating, content, session_key):
    """回傳 (是否成功, 給使用者看的訊息)。"""
    if too_many(session_key):
        return False, t("留言太頻繁，請稍後再試")
    if rid not in set(load_restaurants()[ID_COL].tolist()):  # 店家必須真的存在
        return False, t("找不到這家餐廳")
    nickname, content = str(nickname).strip(), str(content).strip()
    if not nickname or len(nickname) > 20:
        return False, t("暱稱必填，且不超過 20 字")
    if not content or len(content) > 500:
        return False, t("評論必填，且不超過 500 字")
    if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
        return False, t("評分必須是 1~5 的整數")

    # 存檔還是可能失敗（例如資料庫被鎖住超過 10 秒、硬碟滿了），所以保留 try
    try:
        save_review(rid, nickname, rating, content)
    except Exception:
        return False, t("目前無法儲存評論，請稍後再試")
    return True, t("評論已送出，謝謝你！")
