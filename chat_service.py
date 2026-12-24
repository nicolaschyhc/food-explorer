"""好友對話（點選式訊息）的資料與權限邏輯；不處理 Flask 畫面或路由。

設計重點：使用者不能自己打字，只能點「選項」送出。
資料庫只存選項的「代號」（例如 reply_yes），顯示時再查下面的清單換成文字。
好處：
- 使用者打不出任何自訂文字 → 不會被塞進惡意程式碼、也不會有不雅內容
- 想改選項文字只要改這個檔案，舊訊息也會跟著顯示新文字

訊息只保留最近 30 天（MESSAGE_KEEP_DAYS），讀取時會過濾、送出新訊息時順便刪掉太舊的。
"""
import sqlite3
from pathlib import Path

from i18n import t   # 翻譯：訊息文字在顯示時才翻（資料庫只存代號）


class ChatError(ValueError):
    """對話操作不符合權限或規則時使用（例如對方不是好友、選項不存在、傳太快）。"""


# ------------------------------------------------------------------
# 訊息選項（要增加、修改選項就改這裡）
# 格式：[(分類名稱, [(代號, 顯示文字), ...]), ...]
# ⚠️ 代號一旦用過就不要改名，不然舊訊息會查不到文字；文字可以隨時改
# ------------------------------------------------------------------
QUICK_MESSAGE_GROUPS = [
    ("邀約", [
        ("invite_meal", "要一起吃飯嗎？"),
        ("invite_what", "今天吃什麼？"),
    ]),
    ("回覆", [
        ("reply_yes", "好啊！"),
        ("reply_no", "今天不行"),
        ("reply_later", "晚點再說"),
    ]),
    ("時間", [
        ("time_1130", "11:30 可以嗎？"),
        ("time_1200", "12:00 可以嗎？"),
        ("time_1230", "12:30 可以嗎？"),
        ("time_1800", "18:00 可以嗎？"),
    ]),
    ("地點", [
        ("place_gate", "清大正門見"),
        ("place_dorm", "宿舍樓下見"),
    ]),
    ("其他", [
        ("other_arrived", "我到了"),
        ("other_coming", "快到了"),
        ("other_thanks", "謝謝！"),
    ]),
]

# 表情符號列表（跟上面的訊息選單分開顯示）
EMOJI_MESSAGES = [
    ("emoji_yum", "😋"),
    ("emoji_thumb", "👍"),
    ("emoji_pray", "🙏"),
    ("emoji_laugh", "😂"),
    ("emoji_sad", "🥲"),
    ("emoji_heart", "❤️"),
    ("emoji_noodle", "🍜"),
    ("emoji_bento", "🍱"),
    ("emoji_burger", "🍔"),
    ("emoji_party", "🎉"),
    ("emoji_sleep", "😴"),
    ("emoji_run", "🏃"),
]

# 「推薦一間店」：這個代號的訊息會多帶一間店（shop_id），對方點了可以打開店家頁
RECOMMEND_SHOP_KEY = "recommend_shop"
RECOMMEND_SHOP_TEXT = "推薦你這間："

MESSAGE_KEEP_DAYS = 30        # 訊息保留天數
MAX_MESSAGES_PER_LOAD = 50    # 打開對話框時最多載入幾則
MIN_SECONDS_BETWEEN = 2       # 防洗版：同一人兩則訊息至少隔幾秒
MAX_MESSAGES_PER_MINUTE = 20  # 防洗版：同一人一分鐘最多幾則

# 把上面的清單整理成「代號 → (種類, 文字)」的字典（dict），查詢比較快
_TEXT_BY_KEY = {}
for _group_name, _options in QUICK_MESSAGE_GROUPS:
    for _key, _text in _options:
        _TEXT_BY_KEY[_key] = ("text", _text)
for _key, _emoji in EMOJI_MESSAGES:
    _TEXT_BY_KEY[_key] = ("emoji", _emoji)
_TEXT_BY_KEY[RECOMMEND_SHOP_KEY] = ("shop", RECOMMEND_SHOP_TEXT)

# SQLite 的時間寫法：strftime(..., 'now', '-30 days') 代表「現在往前 30 天」的時間。
# '-30 days' 這段用 ? 佔位符傳進 SQL
_KEEP_MODIFIER = f"-{MESSAGE_KEEP_DAYS} days"


def _connect(database_path):
    connection = sqlite3.connect(str(database_path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(database_path):
    """建立訊息資料表；已存在時不會清除任何資料。要在 users 資料表建立之後呼叫。"""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = _connect(path)
    try:
        # shop_id、shop_name 只有「推薦一間店」會用到；店名存一份備份，
        # 萬一試算表的店被刪掉或改名，舊訊息還看得懂
        # 索引（INDEX）像書的目錄，讓資料庫找「某兩人之間的訊息」時不用整張表翻一遍
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS friend_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                message_key TEXT NOT NULL,
                shop_id INTEGER,
                shop_name TEXT,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                read_at TEXT,
                CHECK (sender_id != recipient_id)
            );
            CREATE INDEX IF NOT EXISTS idx_friend_messages_pair
                ON friend_messages (sender_id, recipient_id, id);
            CREATE INDEX IF NOT EXISTS idx_friend_messages_unread
                ON friend_messages (recipient_id, read_at);
            """
        )
        connection.commit()
    finally:
        connection.close()


def message_text(message_key):
    """代號 → (種類, 文字)。種類是 text / emoji / shop；找不到的代號回傳 None。"""
    return _TEXT_BY_KEY.get(message_key)


def _find_friend(connection, user_id, friend_code):
    """用好友代碼找到對方，並確認兩人是好友；不是就丟出 ChatError。"""
    friend = connection.execute(
        "SELECT id, display_name, friend_code FROM users "
        "WHERE friend_code = ? COLLATE NOCASE AND is_guest = 0",
        ((friend_code or "").strip().upper(),),
    ).fetchone()
    if friend is None or friend["id"] == user_id:
        raise ChatError(t("找不到這位好友。"))
    # friendships 存的時候小的 id 放前面（user_a_id < user_b_id），查的時候也要先排序
    user_a_id, user_b_id = sorted((user_id, friend["id"]))
    is_friend = connection.execute(
        "SELECT 1 FROM friendships WHERE user_a_id = ? AND user_b_id = ?",
        (user_a_id, user_b_id),
    ).fetchone()
    if is_friend is None:
        raise ChatError(t("只能和好友互傳訊息。"))
    return friend


def _message_dict(row, user_id):
    """把資料庫的一列轉成要回傳給瀏覽器的格式（只給代號對應的文字，不給對方的帳號）。"""
    found = message_text(row["message_key"])
    kind, text = found if found else ("text", "（此訊息已無法顯示）")
    if kind != "emoji":
        # 資料庫只存代號，這裡才把句子翻成「讀的人」選的語言：
        # 同一則訊息，英文使用者看到英文、中文使用者看到中文（表情符號不用翻）
        text = t(text)
    message = {
        "id": row["id"],
        "mine": row["sender_id"] == user_id,   # 是不是我傳的（畫面上靠右）
        "kind": kind,
        "text": text,
        "created_at": row["created_at"],
    }
    if kind == "shop":
        message["shop_id"] = row["shop_id"]
        message["shop_name"] = row["shop_name"] or t("（店家資料已移除）")
    return message


def send_message(database_path, sender_id, friend_code, message_key,
                 shop_id=None, shop_name=None):
    """送出一則訊息。代號必須在選項清單裡；「推薦一間店」要另外給 shop_id 和 shop_name。

    shop_id 是否真的存在，由呼叫的人（app.py）先跟店家資料核對過。
    回傳剛送出的訊息（格式同 get_conversation 的每一則）。
    """
    found = message_text(message_key)
    if found is None:
        raise ChatError(t("沒有這個訊息選項。"))
    if found[0] == "shop":
        if shop_id is None or not shop_name:
            raise ChatError(t("請選一間要推薦的店。"))
    else:
        shop_id, shop_name = None, None   # 其他訊息不帶店家

    connection = _connect(database_path)
    try:
        # BEGIN IMMEDIATE：先「鎖住」資料庫再檢查，避免兩個請求同時通過防洗版檢查
        connection.execute("BEGIN IMMEDIATE")
        friend = _find_friend(connection, sender_id, friend_code)

        # 防洗版：看看這個人最近傳了幾則
        recent = connection.execute(
            "SELECT "
            "SUM(CASE WHEN created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?) THEN 1 ELSE 0 END) AS just_now, "
            "COUNT(*) AS last_minute "
            "FROM friend_messages "
            "WHERE sender_id = ? AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-60 seconds')",
            (f"-{MIN_SECONDS_BETWEEN} seconds", sender_id),
        ).fetchone()
        if (recent["just_now"] or 0) > 0:
            raise ChatError(t("傳太快了，請稍等一下再送。"))
        if recent["last_minute"] >= MAX_MESSAGES_PER_MINUTE:
            raise ChatError(t("一分鐘內傳太多則了，請休息一下。"))

        cursor = connection.execute(
            "INSERT INTO friend_messages "
            "(sender_id, recipient_id, message_key, shop_id, shop_name) "
            "VALUES (?, ?, ?, ?, ?)",
            (sender_id, friend["id"], message_key, shop_id, shop_name),
        )
        # 順便刪掉超過保留天數的舊訊息（所有人的），資料庫才不會一直變大
        connection.execute(
            "DELETE FROM friend_messages "
            "WHERE created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
            (_KEEP_MODIFIER,),
        )
        row = connection.execute(
            "SELECT * FROM friend_messages WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        connection.commit()
        return _message_dict(row, sender_id)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_conversation(database_path, user_id, friend_code, after_id=0):
    """讀取我和某位好友的對話，並把對方傳給我的訊息標成已讀。

    after_id=0：打開對話框時，拿最近 MAX_MESSAGES_PER_LOAD 則
    after_id=N：之後每幾秒問一次，只拿 id 比 N 大的新訊息
    回傳 (好友資料, 訊息清單)，訊息由舊到新排列。
    """
    after_id = max(0, int(after_id or 0))
    connection = _connect(database_path)
    try:
        friend = _find_friend(connection, user_id, friend_code)
        # 先「由新到舊」拿最近的幾則，下面再反轉成由舊到新
        rows = connection.execute(
            "SELECT * FROM friend_messages "
            "WHERE ((sender_id = ? AND recipient_id = ?) OR (sender_id = ? AND recipient_id = ?)) "
            "AND id > ? AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?) "
            "ORDER BY id DESC LIMIT ?",
            (user_id, friend["id"], friend["id"], user_id,
             after_id, _KEEP_MODIFIER, MAX_MESSAGES_PER_LOAD),
        ).fetchall()
        connection.execute(
            "UPDATE friend_messages SET read_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE sender_id = ? AND recipient_id = ? AND read_at IS NULL",
            (friend["id"], user_id),
        )
        connection.commit()
        messages = [_message_dict(row, user_id) for row in reversed(rows)]
        return (
            {"display_name": friend["display_name"], "friend_code": friend["friend_code"]},
            messages,
        )
    finally:
        connection.close()


def get_unread_summary(database_path, user_id):
    """列出「誰傳了幾則我還沒讀的訊息」，給好友列表的未讀數和 🔔 通知用。

    回傳清單，每一項：{display_name, friend_code, count, latest_at}，最新的排前面。
    只算 30 天內、而且現在仍是好友的人。
    """
    connection = _connect(database_path)
    try:
        rows = connection.execute(
            "SELECT u.display_name, u.friend_code, COUNT(*) AS count, "
            "MAX(m.created_at) AS latest_at "
            "FROM friend_messages AS m "
            "JOIN users AS u ON u.id = m.sender_id "
            "JOIN friendships AS f ON "
            "  (f.user_a_id = m.sender_id AND f.user_b_id = m.recipient_id) "
            "  OR (f.user_a_id = m.recipient_id AND f.user_b_id = m.sender_id) "
            "WHERE m.recipient_id = ? AND m.read_at IS NULL "
            "AND m.created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?) "
            "GROUP BY m.sender_id "
            "ORDER BY latest_at DESC",
            (user_id, _KEEP_MODIFIER),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()
