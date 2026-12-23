"""回報的儲存層：使用者回報（錯誤、店家資料有誤、建議新店）和人潮回報都存在 SQLite 資料庫（預設 data/reports.db）。

跟評論的 review_store.py 寫法一樣（打開 → 做事 → 存檔 → 關閉），但是：
- 存在另一個檔案 reports.db，回報壞掉不會影響評論
- 時間一律存 UTC 文字（"2026-12-14T11:20:00Z"），顯示時再用 time_utils.taipei_text() 轉台北時間
- 這裡只負責「存、查」，驗證和限頻的規則在 report_service.py

對外的函式：
- 網站用：init_db()、add_report()、count_since()、exists_since()、list_reports()、
          multi_report_keys()、pending_count()、update_status()
- 人潮回報（階段 2）：add_crowd()、get_crowd()、set_crowd_wait()、crowd_count_since()、
          crowd_exists_since()、crowd_since()
- 管理工具用（tools/reviews_admin.py）：export_pending_csv()、backup()、
          count_crowd_between()、delete_crowd_between()、delete_crowd_by_prefix()
"""
import csv
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import config
from time_utils import now_taipei, utc_text

KINDS = ("shop_fix", "new_shop", "bug")                          # 店家資料有誤／建議新店／錯誤回報
STATUSES = ("pending", "accepted", "rejected", "duplicate")      # 待處理／已採用／不採用／重複
BUSY_TIMEOUT_SECONDS = 10

# 資料表的設計圖。CHECK 是資料庫自己的最後一道防線：kind、status 只能是上面列的值。
# 註：CHECK 裡的清單要跟上面 KINDS、STATUSES 一致；資料表建好後很難改規則，新增種類前要先想清楚。
SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback_reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT    NOT NULL CHECK (kind IN ('shop_fix', 'new_shop', 'bug')),
    shop_id     INTEGER CHECK (shop_id IS NULL OR typeof(shop_id) = 'integer'),
    field       TEXT,
    suggestion  TEXT    NOT NULL CHECK (length(trim(suggestion)) > 0),
    contact     TEXT,
    page_url    TEXT,
    user_agent  TEXT,
    device_hash TEXT    NOT NULL,
    user_id     INTEGER,
    status      TEXT    NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'accepted', 'rejected', 'duplicate')),
    admin_note  TEXT,
    created_at  TEXT    NOT NULL,
    handled_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_reports_status ON feedback_reports (status);
CREATE INDEX IF NOT EXISTS idx_reports_shop_field ON feedback_reports (shop_id, field);
CREATE INDEX IF NOT EXISTS idx_reports_device_time ON feedback_reports (device_hash, created_at);

-- 人潮回報（階段 2）：不用審核，送出就納入計算，所以沒有 status 欄位
CREATE TABLE IF NOT EXISTS crowd_reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id      INTEGER NOT NULL,
    level        INTEGER NOT NULL CHECK (level IN (1, 2, 3)),
    wait_minutes INTEGER CHECK (wait_minutes IS NULL OR (wait_minutes BETWEEN 0 AND 120)),
    created_at   TEXT    NOT NULL,
    device_hash  TEXT    NOT NULL,
    user_id      INTEGER
);
CREATE INDEX IF NOT EXISTS idx_crowd_shop_time ON crowd_reports (shop_id, created_at);
CREATE INDEX IF NOT EXISTS idx_crowd_device_time ON crowd_reports (device_hash, created_at);
"""
# crowd_reports 欄位說明：
#   level：1 = 空、2 = 普通、3 = 擠
#   wait_minutes：排隊大約幾分鐘（選填，0～120），送出後才補填，所以一開始常常是空的
#   不存任何位置資訊（位置只留在使用者的手機，見 CLAUDE.md）
# 索引（INDEX）像書的目錄：(shop_id, created_at) 讓「某幾間店最近 45 分鐘」查得快，
#   (device_hash, created_at) 讓限頻「這個裝置最近送了幾筆」查得快。
# 欄位說明（field 的意思依 kind 而不同）：
#   shop_fix：field = 哪裡不對（營業時間、已歇業…），suggestion = 使用者建議的內容
#   bug     ：field = 問題類型（畫面跑版、功能壞掉…），suggestion = 問題描述
#   new_shop：field 空白，suggestion = 店名、地點、類別、備註合併成的多行文字

COLUMNS = ["id", "kind", "shop_id", "field", "suggestion", "contact", "page_url", "user_agent",
           "device_hash", "user_id", "status", "admin_note", "created_at", "handled_at"]

_state = {"ready_path": None}


@contextmanager
def _connect():
    """打開資料庫給 with 區塊用，結束時存檔並關閉；出錯就整批取消（跟 review_store._connect 一樣）。"""
    path = config.reports_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS)
    # row_factory = sqlite3.Row：查詢結果可以用欄位名稱取值，例如 row["kind"]，不用記第幾欄
    conn.row_factory = sqlite3.Row
    try:
        if _state["ready_path"] != path:
            conn.executescript(SCHEMA)      # 資料表不存在就建立，已經有就跳過
            _state["ready_path"] = path
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """程式啟動時呼叫一次：確認資料庫和資料表存在（不會清掉任何資料）。"""
    with _connect():
        pass


def add_report(kind, suggestion, device_hash, shop_id=None, field=None, contact=None,
               page_url=None, user_agent=None, user_id=None):
    """新增一筆回報，回傳新回報的編號。時間自動用現在的 UTC。"""
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO feedback_reports "
            "(kind, shop_id, field, suggestion, contact, page_url, user_agent, device_hash, user_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (kind, shop_id, field, suggestion, contact, page_url, user_agent, device_hash, user_id,
             utc_text()),
        )
        return cursor.lastrowid


def count_since(device_hash, user_id, since_text):
    """這個裝置（或這個登入帳號）從 since_text（UTC 文字）之後送了幾筆回報。
    user_id 是 None 時，「user_id = NULL」在 SQL 裡永遠不成立，所以只會比對裝置。"""
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM feedback_reports "
            "WHERE (device_hash = ? OR user_id = ?) AND created_at >= ?",
            (device_hash, user_id, since_text),
        ).fetchone()
        return row[0]


def exists_since(device_hash, user_id, shop_id, field, since_text):
    """這個裝置（或帳號）從 since_text 之後，是不是已經回報過同一間店的同一個欄位。"""
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM feedback_reports "
            "WHERE (device_hash = ? OR user_id = ?) AND shop_id = ? AND field = ? AND created_at >= ? "
            "LIMIT 1",
            (device_hash, user_id, shop_id, field, since_text),
        ).fetchone()
        return row is not None


def list_reports(kind=None, status=None):
    """依類別、狀態篩選（None = 不篩選），新的在前，回傳 list of dict。"""
    # 只有「欄位名稱」是程式自己寫死的；使用者選的值一律放進 params，用 ? 傳給資料庫
    conditions, params = [], []
    if kind:
        conditions.append("kind = ?")
        params.append(kind)
    if status:
        conditions.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    with _connect() as conn:
        rows = conn.execute(f"SELECT * FROM feedback_reports {where} ORDER BY id DESC", params).fetchall()
        return [dict(r) for r in rows]


def multi_report_keys(min_devices):
    """找出「同一間店、同一欄位」被至少 min_devices 個不同裝置回報（還在 pending）的組合。
    回傳 {(shop_id, field), ...}。

    新觀念：GROUP BY 把相同 (shop_id, field) 的回報分成一組；
    COUNT(DISTINCT device_hash) 算這組裡有幾個「不同的」裝置；HAVING 是「分組之後」的篩選條件。"""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT shop_id, field FROM feedback_reports "
            "WHERE kind = 'shop_fix' AND status = 'pending' "
            "GROUP BY shop_id, field HAVING COUNT(DISTINCT device_hash) >= ?",
            (min_devices,),
        ).fetchall()
        return {(r["shop_id"], r["field"]) for r in rows}


def pending_count():
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM feedback_reports WHERE status = 'pending'").fetchone()[0]


def update_status(report_id, status, admin_note):
    """改狀態和備註。改成 pending 以外的狀態時記下處理時間；改回 pending 就清掉。
    有改到回傳 True，找不到這筆回傳 False。"""
    handled_at = None if status == "pending" else utc_text()
    with _connect() as conn:
        cursor = conn.execute(
            "UPDATE feedback_reports SET status = ?, admin_note = ?, handled_at = ? WHERE id = ?",
            (status, admin_note, handled_at, report_id),
        )
        return cursor.rowcount > 0


# ------------------------------------------------------------------
# 人潮回報（階段 2）：規則（限頻、營業判斷、標籤計算）在 report_service.py
# ------------------------------------------------------------------
def add_crowd(shop_id, level, device_hash, user_id=None, wait_minutes=None, created_at=None):
    """新增一筆人潮回報，回傳編號。created_at 不給 = 現在的 UTC；
    測試和 demo 工具可以傳一個「以前的」UTC 文字，模擬不同時間的回報。"""
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO crowd_reports (shop_id, level, wait_minutes, created_at, device_hash, user_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (shop_id, level, wait_minutes, created_at or utc_text(), device_hash, user_id),
        )
        return cursor.lastrowid


def get_crowd(report_id):
    """用編號拿一筆人潮回報（dict），找不到回傳 None。"""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM crowd_reports WHERE id = ?", (report_id,)).fetchone()
        return dict(row) if row else None


def set_crowd_wait(report_id, wait_minutes):
    """補填排隊分鐘數。只有「還沒填過」的才會更新（WHERE wait_minutes IS NULL），
    所以不能一直改來改去。有更新到回傳 True。"""
    with _connect() as conn:
        cursor = conn.execute(
            "UPDATE crowd_reports SET wait_minutes = ? WHERE id = ? AND wait_minutes IS NULL",
            (wait_minutes, report_id),
        )
        return cursor.rowcount > 0


def crowd_count_since(device_hash, user_id, since_text):
    """這個裝置（或登入帳號）從 since_text 之後送了幾筆人潮回報（寫法同 count_since）。"""
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM crowd_reports "
            "WHERE (device_hash = ? OR user_id = ?) AND created_at >= ?",
            (device_hash, user_id, since_text),
        ).fetchone()
        return row[0]


def crowd_exists_since(device_hash, user_id, shop_id, since_text):
    """這個裝置（或帳號）從 since_text 之後，是不是已經回報過這間店的人潮。"""
    with _connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM crowd_reports "
            "WHERE (device_hash = ? OR user_id = ?) AND shop_id = ? AND created_at >= ? LIMIT 1",
            (device_hash, user_id, shop_id, since_text),
        ).fetchone()
        return row is not None


def crowd_since(shop_ids, since_text):
    """一次查詢抓出「這些店」從 since_text 之後的所有人潮回報，回傳 list of dict。
    店家卡片一次要顯示很多間店，用這個函式查一次就好，不要每間店各查一次。

    新觀念：SQL 的 IN (?, ?, ?) = 「shop_id 是清單裡的任何一個」。
    清單有幾個值就要幾個 ?，所以用程式產生「?, ?, ?」這串文字；
    f-string 只拼進問號（程式自己產生的），店家代號本身還是用 ? 傳給資料庫。"""
    shop_ids = list(shop_ids)
    if not shop_ids:
        return []
    marks = ", ".join("?" * len(shop_ids))   # 3 間店 → "?, ?, ?"
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT shop_id, level, wait_minutes, created_at, device_hash FROM crowd_reports "
            f"WHERE shop_id IN ({marks}) AND created_at >= ?",
            [*shop_ids, since_text],
        ).fetchall()
        return [dict(r) for r in rows]


# ------------------------------------------------------------------
# 管理工具用（tools/reviews_admin.py）
# ------------------------------------------------------------------
def export_pending_csv(path):
    """把還沒處理（pending）的回報匯出成 CSV，回傳筆數。
    不匯出 device_hash、user_agent（處理回報用不到，少一份就少一份外流的風險）。"""
    columns = ["id", "kind", "shop_id", "field", "suggestion", "contact", "page_url", "created_at"]
    rows = list_reports(status="pending")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig：Excel 打開中文才不會亂碼
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def backup(dest_dir=None):
    """把 reports.db 完整備份成另一個 .db 檔，回傳路徑。預設放在 data/backups/（做法同 review_store.backup）。"""
    dest_dir = Path(dest_dir) if dest_dir else config.reports_db_path().parent / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"reports-{now_taipei():%Y%m%d-%H%M%S}.db"
    with _connect() as source:
        target = sqlite3.connect(dest)
        try:
            source.backup(target)
        finally:
            target.close()
    return dest


def count_crowd_between(shop_id, start_text, end_text):
    """某間店在 [start_text, end_text) 這段時間（UTC 文字）有幾筆人潮回報。刪除前先給管理員確認用。"""
    with _connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM crowd_reports WHERE shop_id = ? AND created_at >= ? AND created_at < ?",
            (shop_id, start_text, end_text),
        ).fetchone()[0]


def delete_crowd_between(shop_id, start_text, end_text):
    """刪除某間店在 [start_text, end_text) 的人潮回報（處理惡意灌資料），回傳刪了幾筆。"""
    with _connect() as conn:
        cursor = conn.execute(
            "DELETE FROM crowd_reports WHERE shop_id = ? AND created_at >= ? AND created_at < ?",
            (shop_id, start_text, end_text),
        )
        return cursor.rowcount


def delete_crowd_by_prefix(prefix):
    """刪除 device_hash 以 prefix 開頭的人潮回報（demo 假資料都用 "demo-" 開頭），回傳刪了幾筆。

    新觀念：LIKE 'demo-%' 的 % 代表「後面接什麼都可以」。
    prefix 裡如果有 % 或 _ 會被當成萬用字元，所以用 ESCAPE 把它們變回普通字元。"""
    pattern = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with _connect() as conn:
        cursor = conn.execute(
            "DELETE FROM crowd_reports WHERE device_hash LIKE ? ESCAPE '\\'", (pattern,))
        return cursor.rowcount
