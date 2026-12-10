"""帳號資料與驗證邏輯；不處理 Flask 畫面或路由。"""
import secrets
import sqlite3
import string
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash


class AuthValidationError(ValueError):
    """註冊資料不符合規則時使用。"""


class UsernameTakenError(ValueError):
    """使用者名稱已被使用時使用。"""


def _connect(database_path):
    connection = sqlite3.connect(str(database_path), timeout=10)
    connection.row_factory = sqlite3.Row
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
    finally:
        connection.close()


def validate_registration(username, display_name, password):
    username = username or ""
    display_name = (display_name or "").strip()
    password = password or ""

    if not 2 <= len(username) <= 20 or any(char.isspace() for char in username):
        raise AuthValidationError("使用者名稱需為 2 到 20 個字，且不可包含空白。")
    if not display_name:
        raise AuthValidationError("請輸入顯示名稱。")
    has_english_letter = any(char.isalpha() and char.isascii() for char in password)
    has_ascii_digit = any(char.isdigit() and char.isascii() for char in password)
    if len(password) < 8 or not has_english_letter or not has_ascii_digit:
        raise AuthValidationError("密碼至少 8 碼，並須包含英文字母與數字。")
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
            raise UsernameTakenError("這個使用者名稱已被註冊，請換一個名稱。")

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
