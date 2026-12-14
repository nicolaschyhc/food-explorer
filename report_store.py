"""回報的儲存層：使用者回報（錯誤、店家資料有誤、建議新店）存在 SQLite 資料庫（預設 data/reports.db）。

跟評論的 review_store.py 寫法一樣（打開 → 做事 → 存檔 → 關閉），但是：
- 存在另一個檔案 reports.db，回報壞掉不會影響評論
- 時間一律存 UTC 文字（"2026-12-14T11:20:00Z"），顯示時再用 time_utils.taipei_text() 轉台北時間
- 這裡只負責「存、查」，驗證和限頻的規則在 report_service.py

對外的函式：
- 網站用：init_db()、add_report()、count_since()、exists_since()、list_reports()、
          multi_report_keys()、pending_count()、update_status()
- 管理工具用（tools/reviews_admin.py）：export_pending_csv()、backup()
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
"""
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
