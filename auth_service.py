"""帳號資料與驗證邏輯；不處理 Flask 畫面或路由。"""
import secrets
import sqlite3
import string
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash
from i18n import t   # 翻譯：錯誤訊息在網頁請求裡會變成使用者選的語言


class AuthValidationError(ValueError):
    """註冊資料不符合規則時使用。"""


class UsernameTakenError(ValueError):
    """使用者名稱已被使用時使用。"""


class FriendActionError(ValueError):
    """好友邀請操作不符合目前狀態時使用。"""


def _connect(database_path):
    connection = sqlite3.connect(str(database_path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(database_path):
    """建立帳號資料表；已存在時不會清除任何資料。"""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = _connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                friend_code TEXT NOT NULL UNIQUE,
                is_guest INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            """
        )
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(users)")
        }
        if "last_seen" not in columns:
            connection.execute("ALTER TABLE users ADD COLUMN last_seen TEXT")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS friend_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'accepted', 'declined')),
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                responded_at TEXT,
                CHECK (sender_id != recipient_id)
            );
            CREATE INDEX IF NOT EXISTS idx_friend_requests_recipient
                ON friend_requests (recipient_id, status, created_at);
            CREATE TABLE IF NOT EXISTS friendships (
                user_a_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                user_b_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                PRIMARY KEY (user_a_id, user_b_id),
                CHECK (user_a_id < user_b_id)
            );
            """
        )
    finally:
        connection.close()


def validate_registration(username, display_name, password):
    username = username or ""
    display_name = (display_name or "").strip()
    password = password or ""

    if not 2 <= len(username) <= 20 or any(char.isspace() for char in username):
        raise AuthValidationError(t("使用者名稱需為 2 到 20 個字，且不可包含空白。"))
    if not display_name:
        raise AuthValidationError(t("請輸入顯示名稱。"))
    has_english_letter = any(char.isalpha() and char.isascii() for char in password)
    has_ascii_digit = any(char.isdigit() and char.isascii() for char in password)
    if len(password) < 8 or not has_english_letter or not has_ascii_digit:
        raise AuthValidationError(t("密碼至少 8 碼，並須包含英文字母與數字。"))
    return username, display_name


def _new_friend_code(connection):
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        existing = connection.execute(
            "SELECT 1 FROM users WHERE friend_code = ?", (code,)
        ).fetchone()
        if existing is None:
            return code
    raise RuntimeError("無法產生唯一的好友代碼")


def _public_user(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "friend_code": row["friend_code"],
        "is_guest": bool(row["is_guest"]),
        "created_at": row["created_at"],
    }


def get_user_by_id(database_path, user_id):
    connection = _connect(database_path)
    try:
        row = connection.execute(
            "SELECT id, username, display_name, friend_code, is_guest, created_at "
            "FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return _public_user(row)
    finally:
        connection.close()


def register_user(database_path, username, display_name, password):
    username, display_name = validate_registration(username, display_name, password)
    password_hash = generate_password_hash(password)
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        if exists is not None:
            raise UsernameTakenError(t("這個使用者名稱已被註冊，請換一個名稱。"))

        friend_code = _new_friend_code(connection)
        cursor = connection.execute(
            "INSERT INTO users (username, password_hash, display_name, friend_code, is_guest) "
            "VALUES (?, ?, ?, ?, 0)",
            (username, password_hash, display_name, friend_code),
        )
        user_id = cursor.lastrowid
        connection.commit()
        row = connection.execute(
            "SELECT id, username, display_name, friend_code, is_guest, created_at "
            "FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return _public_user(row)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def authenticate_user(database_path, username, password):
    connection = _connect(database_path)
    try:
        row = connection.execute(
            "SELECT id, username, password_hash, display_name, friend_code, is_guest, created_at "
            "FROM users WHERE username = ? COLLATE NOCASE",
            (username or "",),
        ).fetchone()
        if row is None or not check_password_hash(row["password_hash"], password or ""):
            return None
        return _public_user(row)
    finally:
        connection.close()


def update_display_name(database_path, user_id, display_name):
    """修改登入者的顯示名稱；顯示名稱不可空白。"""
    display_name = (display_name or "").strip()
    if not display_name:
        raise AuthValidationError(t("請輸入顯示名稱。"))
    connection = _connect(database_path)
    try:
        connection.execute(
            "UPDATE users SET display_name = ? WHERE id = ?",
            (display_name, user_id),
        )
        connection.commit()
        row = connection.execute(
            "SELECT id, username, display_name, friend_code, is_guest, created_at "
            "FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return _public_user(row)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_password(database_path, user_id, current_password, new_password):
    """確認舊密碼後再更新密碼，並沿用註冊時的密碼規則。"""
    new_password = new_password or ""
    has_english_letter = any(char.isalpha() and char.isascii() for char in new_password)
    has_ascii_digit = any(char.isdigit() and char.isascii() for char in new_password)
    if len(new_password) < 8 or not has_english_letter or not has_ascii_digit:
        raise AuthValidationError(t("密碼至少 8 碼，並須包含英文字母與數字。"))

    connection = _connect(database_path)
    try:
        row = connection.execute(
            "SELECT password_hash FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if row is None or not check_password_hash(row["password_hash"], current_password or ""):
            raise AuthValidationError(t("目前密碼不正確。"))
        connection.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), user_id),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def search_users(database_path, user_id, query, limit=20):
    """用好友代碼精確搜尋，或用顯示名稱片段搜尋；不回傳登入帳號。"""
    query = (query or "").strip()[:40]
    if not query:
        return []
    escaped_name = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    connection = _connect(database_path)
    try:
        rows = connection.execute(
            "SELECT display_name, friend_code FROM users "
            "WHERE id != ? AND is_guest = 0 "
            "AND (friend_code = ? COLLATE NOCASE OR display_name LIKE ? ESCAPE '!') "
            "ORDER BY display_name COLLATE NOCASE, friend_code LIMIT ?",
            (user_id, query.upper(), f"%{escaped_name}%", max(1, min(limit, 50))),
        ).fetchall()
        return [
            {"display_name": row["display_name"], "friend_code": row["friend_code"]}
            for row in rows
        ]
    finally:
        connection.close()


def send_friend_request(database_path, sender_id, friend_code):
    """依好友代碼送出邀請；同一對使用者不能重複建立待處理邀請。"""
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        recipient = connection.execute(
            "SELECT id FROM users WHERE friend_code = ? COLLATE NOCASE AND is_guest = 0",
            ((friend_code or "").strip().upper(),),
        ).fetchone()
        if recipient is None:
            raise FriendActionError(t("找不到這個好友代碼。"))
        recipient_id = recipient["id"]
        if recipient_id == sender_id:
            raise FriendActionError(t("不能加自己為好友。"))

        user_a_id, user_b_id = sorted((sender_id, recipient_id))
        existing_friend = connection.execute(
            "SELECT 1 FROM friendships WHERE user_a_id = ? AND user_b_id = ?",
            (user_a_id, user_b_id),
        ).fetchone()
        if existing_friend is not None:
            raise FriendActionError(t("你們已經是好友了。"))

        pending = connection.execute(
            "SELECT sender_id FROM friend_requests "
            "WHERE status = 'pending' AND "
            "((sender_id = ? AND recipient_id = ?) OR (sender_id = ? AND recipient_id = ?))",
            (sender_id, recipient_id, recipient_id, sender_id),
        ).fetchone()
        if pending is not None:
            if pending["sender_id"] == sender_id:
                raise FriendActionError(t("已送出好友邀請。"))
            raise FriendActionError(t("對方已傳送邀請，請到「好友邀請」分頁處理。"))

        connection.execute(
            "INSERT INTO friend_requests (sender_id, recipient_id) VALUES (?, ?)",
            (sender_id, recipient_id),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def respond_to_friend_request(database_path, request_id, recipient_id, accept):
    """只有邀請的接收者可以接受或拒絕尚未處理的邀請。"""
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        invite = connection.execute(
            "SELECT sender_id FROM friend_requests "
            "WHERE id = ? AND recipient_id = ? AND status = 'pending'",
            (request_id, recipient_id),
        ).fetchone()
        if invite is None:
            raise FriendActionError(t("找不到這筆待處理的好友邀請。"))

        status = "accepted" if accept else "declined"
        connection.execute(
            "UPDATE friend_requests SET status = ?, "
            "responded_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE id = ?",
            (status, request_id),
        )
        if accept:
            user_a_id, user_b_id = sorted((invite["sender_id"], recipient_id))
            connection.execute(
                "INSERT INTO friendships (user_a_id, user_b_id) VALUES (?, ?) "
                "ON CONFLICT(user_a_id, user_b_id) DO NOTHING",
                (user_a_id, user_b_id),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_friend_requests(database_path, recipient_id):
    """列出目前登入者收到、尚未處理的邀請，不包含對方的 username。"""
    connection = _connect(database_path)
    try:
        rows = connection.execute(
            "SELECT r.id, u.display_name, u.friend_code "
            "FROM friend_requests AS r "
            "JOIN users AS u ON u.id = r.sender_id "
            "WHERE r.recipient_id = ? AND r.status = 'pending' "
            "ORDER BY r.created_at DESC, r.id DESC",
            (recipient_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def get_friends(database_path, user_id):
    """列出好友及其最近 2 分鐘是否有活動心跳。"""
    connection = _connect(database_path)
    try:
        rows = connection.execute(
            "SELECT u.display_name, u.friend_code, "
            "CASE WHEN u.last_seen >= "
            "strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-2 minutes') "
            "THEN 1 ELSE 0 END AS is_online "
            "FROM friendships AS f "
            "JOIN users AS u ON u.id = "
            "CASE WHEN f.user_a_id = ? THEN f.user_b_id ELSE f.user_a_id END "
            "WHERE f.user_a_id = ? OR f.user_b_id = ? "
            "ORDER BY u.display_name COLLATE NOCASE, u.friend_code",
            (user_id, user_id, user_id),
        ).fetchall()
        return [
            {
                "display_name": row["display_name"],
                "friend_code": row["friend_code"],
                "is_online": bool(row["is_online"]),
            }
            for row in rows
        ]
    finally:
        connection.close()


def record_presence(database_path, user_id):
    """記錄登入者最近一次活動時間，位置等資訊不會寫入資料庫。"""
    connection = _connect(database_path)
    try:
        connection.execute(
            "UPDATE users SET last_seen = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE id = ?",
            (user_id,),
        )
        connection.commit()
    finally:
        connection.close()
