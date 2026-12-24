"""評論的儲存層：所有評論存在 SQLite 資料庫（預設 data/reviews.db）。

新觀念：SQLite 是什麼？
- 一種「資料庫」，但整個資料庫就是一個檔案（reviews.db），不用另外開資料庫伺服器。
- Python 內建 sqlite3 模組，不用 pip 安裝任何東西。
- 用 SQL 語言跟它溝通：CREATE TABLE（建表）、INSERT（新增）、SELECT（查詢）、DELETE（刪除）。

對外的函式：
- 網站用：load_reviews()、save_review()、last_error()
  名稱、參數、回傳格式都跟以前的 Google 試算表版 / CSV 版一樣，所以 app.py 和 review_service.py 不用改邏輯。
- 管理工具用（tools/reviews_admin.py）：delete_review()、import_reviews()、export_csv()、backup()

11/21 版本存在 Google 試算表；12/03 改成 SQLite（理由見 README 的「資料」一節）。
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

import config
from i18n import t   # 多國語言：錯誤提示在讀出來時才翻譯
from time_utils import now_taipei

REVIEW_COLUMNS = ["shop_id", "nickname", "score", "comment", "time"]
# 時間一律存成 "2026-12-03 13:47" 這種「台北時間」文字。
# 注意：評論因為舊資料都是台北時間，所以維持存台北時間；之後的回報資料庫才改存 UTC（見 time_utils.py）
TIME_FORMAT = "%Y-%m-%d %H:%M"
BUSY_TIMEOUT_SECONDS = 10                  # 資料庫正被別人寫入時，最多排隊等幾秒

# ---------- 資料表的「設計圖」（SQL 語法） ----------
# 每一行是一個欄位：欄位名稱、資料型態、規則。
# - INTEGER PRIMARY KEY AUTOINCREMENT：id 由資料庫自動編號 1, 2, 3…，刪掉的號碼不會再被重複使用，
#   所以「刪除第 7 則」永遠不會刪到別人後來寫的評論。
# - NOT NULL：這欄不能空著。
# - CHECK (...)：資料庫自己檢查的規則，不符合就拒絕寫入（最後一道防線）。
#   typeof(x) = 'integer'：一定要是整數。SQLite 預設很寬鬆，整數欄位也收得下文字，所以要明講。
#   字數上限（暱稱 20 字、評論 500 字）不寫在這裡，由 review_service.py 檢查，
#   因為資料表建好後就很難改規則；之後想放寬字數，只要改 review_service.py 一個地方。
SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id  INTEGER NOT NULL CHECK (typeof(shop_id) = 'integer'),
    nickname TEXT    NOT NULL CHECK (length(trim(nickname)) > 0),
    score    INTEGER NOT NULL CHECK (typeof(score) = 'integer' AND score BETWEEN 1 AND 5),
    comment  TEXT    NOT NULL CHECK (length(trim(comment)) > 0),
    time     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_shop_id ON reviews (shop_id);
"""
# 上面最後一行是「索引」（index）。新觀念：索引就像書最後面的「索引頁」，
# 查「某一家店的評論」時，資料庫可以直接翻到那幾筆，不用從第一筆看到最後一筆。

_state = {"ready_path": None, "error": None}   # ready_path：哪個資料庫檔案已經建好資料表了


# ------------------------------------------------------------------
# 連線：每次存取資料庫都「打開 → 做事 → 存檔 → 關閉」
# ------------------------------------------------------------------
@contextmanager
def _connect():
    """打開資料庫，讓 with 區塊裡的程式使用；區塊結束時自動存檔（commit）並關閉。

    用法：
        with _connect() as conn:
            conn.execute("SQL 指令", (參數, ...))

    新觀念：@contextmanager 讓這個函式可以搭配 with 使用。
    - yield 之前：進入 with 區塊前要做的事（打開資料庫）
    - yield conn：把連線交給 with 區塊使用
    - yield 之後：離開 with 區塊時要做的事（存檔、關閉）

    新觀念：交易（transaction）。
    在同一個 with 區塊裡做的所有修改，要嘛「全部成功」（commit），要嘛「全部取消」（rollback），
    不會發生只寫進一半的情況。例如匯入 100 則評論時第 50 則出錯，前 49 則也會一起取消。
    """
    path = config.reviews_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)   # data/ 資料夾不存在就建立
    # timeout：如果另一個人正在寫入，這次最多等 BUSY_TIMEOUT_SECONDS 秒，而不是馬上失敗
    # 註：網路上常看到用 PRAGMA journal_mode=WAL 加速，但 PythonAnywhere 的硬碟是「網路硬碟」，
    #     WAL 模式在網路硬碟上不可靠，所以這裡維持 SQLite 的預設模式，不要加。
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS)
    try:
        if _state["ready_path"] != path:
            conn.executescript(SCHEMA)      # 第一次用到這個檔案：建立資料表（已經有就跳過）
            _state["ready_path"] = path
        yield conn
        conn.commit()                       # with 區塊順利跑完 → 存檔
    except Exception:
        conn.rollback()                     # 中途出錯 → 這次的修改全部取消
        raise                               # 再把錯誤往外丟，讓呼叫的人知道失敗了
    finally:
        conn.close()                        # 不管成功或失敗，最後一定關閉檔案


def _read_all():
    """把全部評論讀成 pandas 表格（舊的在前、新的在後）。出錯會直接丟出例外。"""
    with _connect() as conn:
        # pd.read_sql_query：執行 SELECT，把結果直接變成 DataFrame，欄位名稱就是 SELECT 後面那些
        # ORDER BY id：照寫入順序排（id 越小越早寫）
        return pd.read_sql_query(
            "SELECT id, shop_id, nickname, score, comment, time FROM reviews ORDER BY id", conn)


# ------------------------------------------------------------------
# 網站用的三個函式（跟以前的試算表版同名、同格式）
# ------------------------------------------------------------------
def last_error():
    """最近一次讀取評論失敗的提示（給使用者看的句子）；沒有失敗回傳 None。

    _state 是大家共用的，所以裡面只存錯誤原因；組成句子、翻譯成使用者的語言，在這裡讀出來時才做。
    """
    if _state["error"] is None:
        return None
    return t("暫時讀不到評論：{error}", error=_state["error"])


def load_reviews():
    """讀取全部評論（舊的在前、新的在後）。

    回傳的表格有 id、shop_id、nickname、score、comment、time 六欄。
    比以前多一個 id 欄（評論編號，刪除時要用），其他程式用不到也不影響。
    讀取失敗時不讓頁面當掉：記下原因、回傳空表格，頁面會用 last_error() 顯示提示。
    """
    try:
        df = _read_all()
        _state["error"] = None
        return df
    except Exception as error:   # 例如檔案權限錯誤、資料庫檔案損壞
        _state["error"] = str(error)   # 只存原因，句子在 last_error() 才組
        return pd.DataFrame(columns=["id"] + REVIEW_COLUMNS)


def save_review(shop_id, nickname, score, comment):
    """新增一筆評論。失敗時丟出例外，由呼叫端（review_service.add_comment）決定怎麼告訴使用者。"""
    with _connect() as conn:
        # 問號 ? 是「佔位符」：SQL 指令和使用者輸入的內容分開送給資料庫，
        # 就算留言寫 "'); DROP TABLE reviews;--" 也只會被當成普通文字存起來（防止 SQL injection 攻擊）。
        # 千萬不要用 f"... VALUES ({comment})" 把使用者輸入直接拼進 SQL。
        conn.execute(
            "INSERT INTO reviews (shop_id, nickname, score, comment, time) VALUES (?, ?, ?, ?, ?)",
            (int(shop_id), str(nickname), int(score), str(comment),
             now_taipei().strftime(TIME_FORMAT)),
        )


# ------------------------------------------------------------------
# 管理工具用的函式（tools/reviews_admin.py 會呼叫）
# ------------------------------------------------------------------
def delete_review(review_id):
    """刪除一則評論（用來刪不當留言）。有刪到回傳 True，找不到這個編號回傳 False。"""
    with _connect() as conn:
        cursor = conn.execute("DELETE FROM reviews WHERE id = ?", (int(review_id),))
        return cursor.rowcount == 1   # rowcount：這個指令實際影響了幾筆資料


def _clean_row(row):
    """檢查一列要匯入的舊評論。合格回傳整理好的 tuple，不合格回傳「原因」字串。"""
    shop_id = pd.to_numeric(row.get("shop_id"), errors="coerce")   # 轉不成數字 → NaN
    score = pd.to_numeric(row.get("score"), errors="coerce")
    # float(x).is_integer()：3.0 → True、3.5 → False（無限大也是 False）
    if pd.isna(shop_id) or not float(shop_id).is_integer():
        return "shop_id 不是整數"
    if pd.isna(score) or not float(score).is_integer() or not 1 <= score <= 5:
        return "score 不是 1~5 的整數"
    texts = []
    for col in ("nickname", "comment", "time"):
        value = row.get(col)
        text = "" if pd.isna(value) else str(value).strip()
        if not text:
            return f"{col} 是空白"
        texts.append(text)
    nickname, comment, time_text = texts
    return int(shop_id), nickname, int(score), comment, time_text


def import_reviews(df):
    """把舊評論（CSV 或試算表讀成的 DataFrame）搬進資料庫。

    - 不合格的列會略過，並回報原因
    - 資料庫裡已經有一模一樣的評論（店家、暱稱、分數、內容、時間都相同）也會略過，
      所以不小心重複執行也不會出現兩份
    回傳 (新增幾筆, [(第幾列, 原因), ...])。第幾列是試算表 / CSV 裡的列號（標題是第 1 列）。
    """
    missing = [c for c in REVIEW_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"缺少欄位：{', '.join(missing)}（第一列必須是 {', '.join(REVIEW_COLUMNS)}）")

    added, skipped = 0, []
    with _connect() as conn:          # 整批放在同一個交易裡：中途出錯就全部取消
        for i, row in enumerate(df.to_dict("records")):
            line = i + 2              # +2：列號從 1 開始，而且第 1 列是標題
            cleaned = _clean_row(row)
            if isinstance(cleaned, str):
                skipped.append((line, cleaned))
                continue
            exists = conn.execute(
                "SELECT 1 FROM reviews WHERE shop_id = ? AND nickname = ? AND score = ? "
                "AND comment = ? AND time = ? LIMIT 1", cleaned).fetchone()
            if exists:
                skipped.append((line, "資料庫裡已經有這則"))
                continue
            conn.execute(
                "INSERT INTO reviews (shop_id, nickname, score, comment, time) VALUES (?, ?, ?, ?, ?)",
                cleaned)
            added += 1
    return added, skipped


def export_csv(path):
    """把全部評論匯出成 CSV（Excel 打得開），回傳匯出幾筆。"""
    df = _read_all()
    df.to_csv(path, index=False, encoding="utf-8-sig")   # utf-8-sig：Excel 打開中文才不會亂碼
    return len(df)


def backup(dest_dir=None):
    """把資料庫完整備份成另一個 .db 檔，回傳備份檔的路徑。預設放在 data/backups/。

    為什麼不直接複製 reviews.db？如果複製到一半剛好有人送出評論，複製出來的檔案可能是壞的。
    sqlite3 的 backup() 會等資料庫處在完整的狀態才複製，網站開著的時候也能安全備份。
    """
    dest_dir = Path(dest_dir) if dest_dir else config.reviews_db_path().parent / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"reviews-{now_taipei():%Y%m%d-%H%M%S}.db"
    with _connect() as source:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
        finally:
            target.close()
    return dest
