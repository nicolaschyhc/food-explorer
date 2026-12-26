"""房間投票的資料與權限邏輯；不處理 Flask 畫面。"""
import sqlite3
from pathlib import Path

from i18n import t   # 翻譯：錯誤訊息在網頁請求裡會變成使用者選的語言


class RoomError(ValueError):
    """房間操作不符合權限或資料規則。"""


def _connect(database_path):
    connection = sqlite3.connect(str(database_path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def init_db(database_path):
    """建立房間投票資料表；已存在的資料不會被刪除。"""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = _connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                host_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            CREATE TABLE IF NOT EXISTS room_members (
                room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                joined_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                PRIMARY KEY (room_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS room_invites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                invitee_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'accepted', 'declined')),
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                responded_at TEXT,
                UNIQUE (room_id, invitee_id)
            );
            CREATE TABLE IF NOT EXISTS polls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                meal_time TEXT,
                note TEXT,
                status TEXT NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'active', 'closed')),
                winner_store_id INTEGER,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                closed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS poll_options (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                poll_id INTEGER NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
                store_id INTEGER NOT NULL,
                UNIQUE (poll_id, store_id)
            );
            CREATE TABLE IF NOT EXISTS votes (
                option_id INTEGER NOT NULL REFERENCES poll_options(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                choice TEXT NOT NULL CHECK (choice IN ('approve', 'reject')),
                updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                PRIMARY KEY (option_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                type TEXT NOT NULL CHECK (type IN ('room_invite', 'poll_started', 'poll_closed')),
                room_id INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
                poll_id INTEGER REFERENCES polls(id) ON DELETE CASCADE,
                message TEXT NOT NULL,
                read_at TEXT,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            CREATE INDEX IF NOT EXISTS idx_room_members_user ON room_members(user_id);
            CREATE INDEX IF NOT EXISTS idx_room_invites_invitee ON room_invites(invitee_id, status);
            CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, read_at, created_at);
            """
        )
        _add_poll_creator_column(connection)
        _add_option_adder_column(connection)
        connection.commit()
    finally:
        connection.close()


def _add_poll_creator_column(connection):
    """幫 polls 資料表加上 created_by（發起人的 user id）欄位。

    以前只有房主能發起投票，所以沒有記錄發起人；現在成員都能發起，
    「只有發起人和房主可以終止」需要知道是誰發起的。
    舊的資料庫（例如 PythonAnywhere 上的）沒有這個欄位，所以 app 啟動時檢查一次：
    沒有就用 ALTER TABLE 加上去（只加欄位，原本的資料都會保留），
    再把舊投票的發起人填成房主（以前只有房主能發起，這樣填是正確的）。
    已經有這個欄位時什麼都不做，所以重複執行也安全。
    """
    # PRAGMA table_info 會列出資料表的每個欄位，row["name"] 是欄位名稱
    columns = [row["name"] for row in connection.execute("PRAGMA table_info(polls)")]
    if "created_by" in columns:
        return
    connection.execute(
        "ALTER TABLE polls ADD COLUMN created_by INTEGER "
        "REFERENCES users(id) ON DELETE SET NULL"
    )
    connection.execute(
        "UPDATE polls SET created_by = "
        "(SELECT host_id FROM rooms WHERE rooms.id = polls.room_id) "
        "WHERE created_by IS NULL"
    )


def _add_option_adder_column(connection):
    """幫 poll_options 加上 added_by（投票開始後「新增選項」的人的 user id）欄位。

    發起投票時就選好的店，added_by 留空（NULL）；只有投票進行中才加進來的店會填。
    所以「added_by 有沒有值」就代表「是不是後來加的」，舊資料不用補。
    跟 _add_poll_creator_column 一樣：沒有這個欄位才加，重複執行也安全。
    """
    columns = [row["name"] for row in connection.execute("PRAGMA table_info(poll_options)")]
    if "added_by" in columns:
        return
    connection.execute(
        "ALTER TABLE poll_options ADD COLUMN added_by INTEGER "
        "REFERENCES users(id) ON DELETE SET NULL"
    )


def _can_manage_poll(room, poll, user_id):
    """發起人或房主才能終止投票、指定勝出店家。"""
    return user_id in (room["host_id"], poll["created_by"])


def _room(connection, room_id):
    return connection.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()


def _is_member(connection, room_id, user_id):
    return connection.execute(
        "SELECT 1 FROM room_members WHERE room_id = ? AND user_id = ?",
        (room_id, user_id),
    ).fetchone() is not None


def _member_count(connection, room_id):
    row = connection.execute(
        "SELECT COUNT(*) AS n FROM room_members WHERE room_id = ?", (room_id,)
    ).fetchone()
    return row["n"]


def create_room(database_path, host_id, name):
    name = (name or "").strip()
    if not name:
        raise RoomError(t("請輸入房間名稱。"))
    if len(name) > 30:
        raise RoomError(t("房間名稱最多 30 字。"))
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            "INSERT INTO rooms (name, host_id) VALUES (?, ?)",
            (name, host_id),
        )
        room_id = cursor.lastrowid
        connection.execute(
            "INSERT INTO room_members (room_id, user_id) VALUES (?, ?)",
            (room_id, host_id),
        )
        connection.commit()
        return room_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_rooms(database_path, user_id):
    connection = _connect(database_path)
    try:
        rows = connection.execute(
            """
            SELECT r.id, r.name, r.host_id,
                   (SELECT COUNT(*) FROM room_members m WHERE m.room_id = r.id) AS member_count,
                   EXISTS (
                       SELECT 1 FROM polls p
                       WHERE p.room_id = r.id AND p.status = 'active'
                   ) AS has_active_poll
            FROM rooms r
            JOIN room_members m ON m.room_id = r.id
            WHERE m.user_id = ?
            ORDER BY r.created_at DESC, r.id DESC
            """,
            (user_id,),
        ).fetchall()
        pending = connection.execute(
            """
            SELECT i.id, i.room_id, r.name AS room_name, u.display_name AS host_name
            FROM room_invites i
            JOIN rooms r ON r.id = i.room_id
            JOIN users u ON u.id = r.host_id
            WHERE i.invitee_id = ? AND i.status = 'pending'
            ORDER BY i.created_at DESC, i.id DESC
            """,
            (user_id,),
        ).fetchall()
        return [dict(row) for row in rows], [dict(row) for row in pending]
    finally:
        connection.close()


def get_room(database_path, room_id, user_id):
    connection = _connect(database_path)
    try:
        room = _room(connection, room_id)
        if room is None:
            raise RoomError(t("找不到這個房間。"))
        if not _is_member(connection, room_id, user_id):
            raise RoomError(t("你不是這個房間的成員。"))
        members = connection.execute(
            """
            SELECT u.id, u.display_name, u.friend_code
            FROM room_members m
            JOIN users u ON u.id = m.user_id
            WHERE m.room_id = ?
            ORDER BY (u.id = ?) DESC, u.display_name COLLATE NOCASE
            """,
            (room_id, room["host_id"]),
        ).fetchall()
        invites = connection.execute(
            """
            SELECT i.id, i.status, u.display_name, u.friend_code
            FROM room_invites i
            JOIN users u ON u.id = i.invitee_id
            WHERE i.room_id = ? AND i.status = 'pending'
            ORDER BY i.created_at DESC
            """,
            (room_id,),
        ).fetchall()
        return {
            "room": dict(room),
            "members": [dict(row) for row in members],
            "invites": [dict(row) for row in invites],
        }
    finally:
        connection.close()


def dissolve_room(database_path, room_id, host_id):
    connection = _connect(database_path)
    try:
        room = _room(connection, room_id)
        if room is None or room["host_id"] != host_id:
            raise RoomError(t("只有主辦人可以解散房間。"))
        connection.execute("DELETE FROM rooms WHERE id = ?", (room_id,))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def leave_room(database_path, room_id, user_id):
    connection = _connect(database_path)
    try:
        room = _room(connection, room_id)
        if room is None:
            raise RoomError(t("找不到這個房間。"))
        if room["host_id"] == user_id:
            raise RoomError(t("主辦人只能解散房間，不能離開。"))
        connection.execute(
            "DELETE FROM room_members WHERE room_id = ? AND user_id = ?",
            (room_id, user_id),
        )
        connection.commit()
    finally:
        connection.close()


def invite_friend(database_path, room_id, host_id, friend_code):
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        room = _room(connection, room_id)
        if room is None:
            raise RoomError(t("找不到這個房間。"))
        if room["host_id"] != host_id:
            raise RoomError(t("只有主辦人可以邀請好友。"))
        invitee = connection.execute(
            "SELECT id FROM users WHERE friend_code = ? COLLATE NOCASE",
            ((friend_code or "").strip().upper(),),
        ).fetchone()
        if invitee is None:
            raise RoomError(t("找不到這個好友代碼。"))
        invitee_id = invitee["id"]
        user_a_id, user_b_id = sorted((host_id, invitee_id))
        friendship = connection.execute(
            "SELECT 1 FROM friendships WHERE user_a_id = ? AND user_b_id = ?",
            (user_a_id, user_b_id),
        ).fetchone()
        if friendship is None:
            raise RoomError(t("只能邀請已經是好友的帳號。"))
        if _is_member(connection, room_id, invitee_id):
            raise RoomError(t("對方已經是房間成員。"))
        pending = connection.execute(
            "SELECT 1 FROM room_invites "
            "WHERE room_id = ? AND invitee_id = ? AND status = 'pending'",
            (room_id, invitee_id),
        ).fetchone()
        if pending:
            raise RoomError(t("已經邀請過對方了。"))
        if _member_count(connection, room_id) >= 20:
            raise RoomError(t("房間已滿。"))
        cursor = connection.execute(
            "INSERT INTO room_invites (room_id, invitee_id, status) "
            "VALUES (?, ?, 'pending')",
            (room_id, invitee_id),
        )
        invite_id = cursor.lastrowid
        connection.execute(
            "INSERT INTO notifications "
            "(user_id, type, room_id, message) VALUES (?, 'room_invite', ?, ?)",
            (invitee_id, room_id, f"{room['name']} 收到一則房間邀請"),
        )
        connection.commit()
        return invite_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def respond_room_invite(database_path, invite_id, user_id, accept):
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        invite = connection.execute(
            "SELECT * FROM room_invites WHERE id = ? AND invitee_id = ? AND status = 'pending'",
            (invite_id, user_id),
        ).fetchone()
        if invite is None:
            raise RoomError(t("找不到這筆待處理的房間邀請。"))
        room_id = invite["room_id"]
        room = _room(connection, room_id)
        if room is None:
            raise RoomError(t("這個房間已不存在。"))
        if accept:
            if _member_count(connection, room_id) >= 20:
                connection.execute(
                    "UPDATE room_invites SET status = 'declined', "
                    "responded_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                    "WHERE id = ?",
                    (invite_id,),
                )
                connection.commit()
                raise RoomError(t("房間已滿"))
            connection.execute(
                "INSERT INTO room_members (room_id, user_id) VALUES (?, ?) "
                "ON CONFLICT(room_id, user_id) DO NOTHING",
                (room_id, user_id),
            )
            status = "accepted"
        else:
            status = "declined"
        connection.execute(
            "UPDATE room_invites SET status = ?, "
            "responded_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE id = ?",
            (status, invite_id),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def create_poll(database_path, room_id, user_id, title, meal_time, note, store_ids):
    """發起投票：房間成員都可以發起，同一個房間可以同時有好幾個進行中的投票。"""
    title = (title or "").strip()
    if not title:
        raise RoomError(t("請輸入投票標題。"))
    unique_ids = []
    for value in store_ids:
        try:
            store_id = int(value)
        except (TypeError, ValueError):
            continue
        if store_id not in unique_ids:
            unique_ids.append(store_id)
    if not 1 <= len(unique_ids) <= 10:
        raise RoomError(t("候選店家需為 1 到 10 間。"))
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        room = _room(connection, room_id)
        if room is None:
            raise RoomError(t("找不到這個房間。"))
        if not _is_member(connection, room_id, user_id):
            raise RoomError(t("你不是這個房間的成員。"))
        cursor = connection.execute(
            "INSERT INTO polls (room_id, title, meal_time, note, status, created_by) "
            "VALUES (?, ?, ?, ?, 'active', ?)",
            (room_id, title[:100], (meal_time or "").strip()[:30],
             (note or "").strip()[:500], user_id),
        )
        poll_id = cursor.lastrowid
        for store_id in unique_ids:
            connection.execute(
                "INSERT INTO poll_options (poll_id, store_id) VALUES (?, ?)",
                (poll_id, store_id),
            )
        members = connection.execute(
            "SELECT user_id FROM room_members WHERE room_id = ?",
            (room_id,),
        ).fetchall()
        for member in members:
            connection.execute(
                "INSERT INTO notifications "
                "(user_id, type, room_id, poll_id, message) "
                "VALUES (?, 'poll_started', ?, ?, ?)",
                (member["user_id"], room_id, poll_id, f"{room['name']} 開啟了一個投票 {title}"),
            )
        connection.commit()
        return poll_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_room_polls(database_path, room_id, user_id):
    connection = _connect(database_path)
    try:
        if not _is_member(connection, room_id, user_id):
            raise RoomError(t("你不是這個房間的成員。"))
        # LEFT JOIN users：順便查出發起人的顯示名稱（帳號被刪掉時會是 None）
        # 排序：進行中的投票排前面，同一種狀態裡新的排前面
        polls = connection.execute(
            "SELECT p.*, u.display_name AS creator_name "
            "FROM polls AS p LEFT JOIN users AS u ON u.id = p.created_by "
            "WHERE p.room_id = ? "
            "ORDER BY (p.status = 'active') DESC, p.created_at DESC, p.id DESC",
            (room_id,),
        ).fetchall()
        result = []
        for poll_row in polls:
            poll = dict(poll_row)
            # LEFT JOIN users：後來新增的選項，順便查出是誰加的（發起時選的店 added_by 是空的）
            options = connection.execute(
                "SELECT o.*, u.display_name AS added_by_name "
                "FROM poll_options AS o LEFT JOIN users AS u ON u.id = o.added_by "
                "WHERE o.poll_id = ? ORDER BY o.id",
                (poll["id"],),
            ).fetchall()
            option_result = []
            for option_row in options:
                option = dict(option_row)
                votes = connection.execute(
                    "SELECT v.choice, COUNT(*) AS n "
                    "FROM votes v "
                    "JOIN room_members m ON m.room_id = ? AND m.user_id = v.user_id "
                    "WHERE v.option_id = ? GROUP BY v.choice",
                    (room_id, option["id"]),
                ).fetchall()
                counts = {row["choice"]: row["n"] for row in votes}
                approved = counts.get("approve", 0)
                rejected = counts.get("reject", 0)
                my_vote = connection.execute(
                    "SELECT choice FROM votes WHERE option_id = ? AND user_id = ?",
                    (option["id"], user_id),
                ).fetchone()
                option_result.append({
                    "id": option["id"],
                    "store_id": option["store_id"],
                    "approve": approved,
                    "reject": rejected,
                    "my_choice": my_vote["choice"] if my_vote else None,
                    "added_by_name": option["added_by_name"],   # None＝發起時就選好的
                })
            voted_users = connection.execute(
                "SELECT COUNT(DISTINCT v.user_id) AS n "
                "FROM poll_options o JOIN votes v ON v.option_id = o.id "
                "JOIN room_members m ON m.room_id = ? AND m.user_id = v.user_id "
                "WHERE o.poll_id = ?",
                (room_id, poll["id"]),
            ).fetchone()["n"]
            poll["options"] = option_result
            poll["voted_count"] = voted_users
            result.append(poll)
        return result
    finally:
        connection.close()


def cast_vote(database_path, room_id, poll_id, option_id, user_id, choice):
    if choice not in ("approve", "reject"):
        raise RoomError(t("請選擇附議或拒絕。"))
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        if not _is_member(connection, room_id, user_id):
            raise RoomError(t("你不是這個房間的成員。"))
        poll = connection.execute(
            "SELECT * FROM polls WHERE id = ? AND room_id = ?",
            (poll_id, room_id),
        ).fetchone()
        if poll is None:
            raise RoomError(t("找不到這個投票。"))
        if poll["status"] != "active":
            raise RoomError(t("投票已結束，不能再修改。"))
        option = connection.execute(
            "SELECT id FROM poll_options WHERE id = ? AND poll_id = ?",
            (option_id, poll_id),
        ).fetchone()
        if option is None:
            raise RoomError(t("找不到這個候選店家。"))
        connection.execute(
            "INSERT INTO votes (option_id, user_id, choice) VALUES (?, ?, ?) "
            "ON CONFLICT(option_id, user_id) "
            "DO UPDATE SET choice = excluded.choice, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
            (option_id, user_id, choice),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


MAX_POLL_OPTIONS = 10   # 一個投票最多幾間候選店家（發起時、之後新增都算在內）


def add_poll_options(database_path, room_id, poll_id, user_id, store_ids):
    """投票進行中，房間成員可以再加候選店家。回傳實際新增了幾間。

    - 已經在投票裡的店會略過（不重複加）；全部都重複時回報錯誤
    - 加完不能超過 MAX_POLL_OPTIONS 間
    - 新選項從 0 票開始，原本選項的票不受影響（票是記在各自的選項上）
    - 不送通知（使用者決定：打開群組就會看到）
    """
    # 整理成不重複的整數清單（亂填的值直接略過）
    new_ids = []
    for value in store_ids:
        try:
            store_id = int(value)
        except (TypeError, ValueError):
            continue
        if store_id not in new_ids:
            new_ids.append(store_id)
    if not new_ids:
        raise RoomError(t("請選擇要新增的店家。"))
    connection = _connect(database_path)
    try:
        # BEGIN IMMEDIATE：先鎖住資料庫，避免兩個人同時加、一起超過 10 間
        connection.execute("BEGIN IMMEDIATE")
        if not _is_member(connection, room_id, user_id):
            raise RoomError(t("你不是這個房間的成員。"))
        poll = connection.execute(
            "SELECT * FROM polls WHERE id = ? AND room_id = ?",
            (poll_id, room_id),
        ).fetchone()
        if poll is None:
            raise RoomError(t("找不到這個投票。"))
        if poll["status"] != "active":
            raise RoomError(t("投票已結束，不能再新增選項。"))
        existing = {
            row["store_id"] for row in connection.execute(
                "SELECT store_id FROM poll_options WHERE poll_id = ?", (poll_id,)
            ).fetchall()
        }
        new_ids = [store_id for store_id in new_ids if store_id not in existing]
        if not new_ids:
            raise RoomError(t("這些店家已經在投票裡了。"))
        remaining = MAX_POLL_OPTIONS - len(existing)
        if len(new_ids) > remaining:
            raise RoomError(t("候選店家最多 10 間，這個投票還能再加 {n} 間。", n=max(remaining, 0)))
        for store_id in new_ids:
            connection.execute(
                "INSERT INTO poll_options (poll_id, store_id, added_by) VALUES (?, ?, ?)",
                (poll_id, store_id, user_id),
            )
        connection.commit()
        return len(new_ids)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def close_poll(database_path, room_id, poll_id, user_id):
    """終止一個投票（只有發起人和房主可以）；只會結束這一個，不影響同房間的其他投票。"""
    connection = _connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        room = _room(connection, room_id)
        if room is None:
            raise RoomError(t("找不到這個房間。"))
        poll = connection.execute(
            "SELECT * FROM polls WHERE id = ? AND room_id = ?",
            (poll_id, room_id),
        ).fetchone()
        if poll is None:
            raise RoomError(t("找不到這個投票。"))
        if not _can_manage_poll(room, poll, user_id):
            raise RoomError(t("只有發起人和主辦人可以終止投票。"))
        if poll["status"] != "active":
            raise RoomError(t("投票已經結束。"))
        options = connection.execute(
            "SELECT o.id, o.store_id, "
            "SUM(CASE WHEN m.user_id IS NOT NULL AND v.choice = 'approve' THEN 1 ELSE 0 END) AS approve_count, "
            "SUM(CASE WHEN m.user_id IS NOT NULL AND v.choice = 'reject' THEN 1 ELSE 0 END) AS reject_count "
            "FROM poll_options o "
            "LEFT JOIN votes v ON v.option_id = o.id "
            "LEFT JOIN room_members m ON m.room_id = ? AND m.user_id = v.user_id "
            "WHERE o.poll_id = ? "
            "GROUP BY o.id, o.store_id "
            "ORDER BY approve_count DESC, reject_count ASC, o.id ASC",
            (room_id, poll_id),
        ).fetchall()
        winner_store_id = options[0]["store_id"] if options else None
        if options and options[0]["approve_count"] == 0:
            winner_store_id = None
        connection.execute(
            "UPDATE polls SET status = 'closed', winner_store_id = ?, "
            "closed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE id = ?",
            (winner_store_id, poll_id),
        )
        members = connection.execute(
            "SELECT user_id FROM room_members WHERE room_id = ?",
            (room_id,),
        ).fetchall()
        for member in members:
            connection.execute(
                "INSERT INTO notifications "
                "(user_id, type, room_id, poll_id, message) "
                "VALUES (?, 'poll_closed', ?, ?, ?)",
                (member["user_id"], room_id, poll_id, f"{room['name']} 的投票 {poll['title']} 已結束"),
            )
        connection.commit()
        return winner_store_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def set_tie_winner(database_path, room_id, poll_id, user_id, store_id):
    """投票結束後手動指定勝出店家（只有發起人和房主可以）。"""
    connection = _connect(database_path)
    try:
        room = _room(connection, room_id)
        if room is None:
            raise RoomError(t("找不到這個房間。"))
        poll = connection.execute(
            "SELECT * FROM polls WHERE id = ? AND room_id = ? AND status = 'closed'",
            (poll_id, room_id),
        ).fetchone()
        if poll is None:
            raise RoomError(t("只有已結束的投票可以指定勝出店家。"))
        if not _can_manage_poll(room, poll, user_id):
            raise RoomError(t("只有發起人和主辦人可以指定並列勝出店家。"))
        option = connection.execute(
            "SELECT 1 FROM poll_options WHERE poll_id = ? AND store_id = ?",
            (poll_id, store_id),
        ).fetchone()
        if option is None:
            raise RoomError(t("這間店不是候選店家。"))
        connection.execute(
            "UPDATE polls SET winner_store_id = ? WHERE id = ?",
            (store_id, poll_id),
        )
        connection.commit()
    finally:
        connection.close()


def get_notifications(database_path, user_id, limit=50):
    connection = _connect(database_path)
    try:
        # LEFT JOIN：順便查出房間名稱和投票標題，顯示時才組成句子（見 notification_text）
        rows = connection.execute(
            "SELECT n.id, n.type, n.room_id, n.poll_id, n.message, n.read_at, n.created_at, "
            "r.name AS room_name, p.title AS poll_title "
            "FROM notifications AS n "
            "LEFT JOIN rooms AS r ON r.id = n.room_id "
            "LEFT JOIN polls AS p ON p.id = n.poll_id "
            "WHERE n.user_id = ? "
            "ORDER BY n.created_at DESC, n.id DESC LIMIT ?",
            (user_id, max(1, min(limit, 100))),
        ).fetchall()
        unread = connection.execute(
            "SELECT COUNT(*) AS n FROM notifications "
            "WHERE user_id = ? AND read_at IS NULL",
            (user_id,),
        ).fetchone()["n"]
        notifications = []
        for row in rows:
            item = dict(row)
            item["message"] = notification_text(item)
            del item["room_name"], item["poll_title"]   # 只是組句子用，不用傳給瀏覽器
            notifications.append(item)
        return notifications, unread
    finally:
        connection.close()


def push_info(database_path, room_id, poll_id=None):
    """推播通知要用的資料：群組名稱、成員 id 清單、投票標題（沒給 poll_id 就是 None）。

    push_service.py 用它決定「推給誰、通知寫什麼」。群組不存在時回傳 None。
    """
    connection = _connect(database_path)
    try:
        room = _room(connection, room_id)
        if room is None:
            return None
        member_ids = [
            row["user_id"] for row in connection.execute(
                "SELECT user_id FROM room_members WHERE room_id = ?", (room_id,)
            ).fetchall()
        ]
        poll_title = None
        if poll_id is not None:
            poll = connection.execute(
                "SELECT title FROM polls WHERE id = ? AND room_id = ?", (poll_id, room_id)
            ).fetchone()
            poll_title = poll["title"] if poll else None
        return {"name": room["name"], "member_ids": member_ids, "poll_title": poll_title}
    finally:
        connection.close()


def notification_text(item):
    """把一筆通知組成要顯示的句子（翻成使用者選的語言）。

    資料庫的 message 欄位存的是寫入當下組好的中文句子，英文使用者看不懂，
    所以改成依通知種類（type）加上房間名稱、投票標題，在顯示時才組句子。
    房間或投票查不到（例如很舊的資料）時，退回顯示資料庫存的那句中文。
    """
    room = item.get("room_name")
    if room is None:
        return item["message"]
    if item["type"] == "room_invite":
        return t("{room} 收到一則房間邀請", room=room)
    if item["type"] == "poll_started" and item.get("poll_title") is not None:
        return t("{room} 開啟了一個投票 {title}", room=room, title=item["poll_title"])
    if item["type"] == "poll_closed":
        # 一個房間可以有好幾個投票，所以句子帶上投票標題，才分得出是哪一個結束了
        if item.get("poll_title") is not None:
            return t("{room} 的投票 {title} 已結束", room=room, title=item["poll_title"])
        return t("{room} 的投票已結束", room=room)
    return item["message"]


def mark_notifications_read(database_path, user_id):
    connection = _connect(database_path)
    try:
        connection.execute(
            "UPDATE notifications "
            "SET read_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
            "WHERE user_id = ? AND read_at IS NULL",
            (user_id,),
        )
        connection.commit()
    finally:
        connection.close()
