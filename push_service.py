"""推播通知（Web Push）：app 關掉時也能收到通知（好友傳訊息、群組邀請、投票開始和結束）。不含 Flask 畫面或路由。

新觀念：Web Push 的流程
1. 使用者在個人資料頁按「開啟」→ 瀏覽器跳出通知權限視窗
2. 同意後，瀏覽器給一組「訂閱資料」（subscription）：
   - endpoint：推播服務的網址（Android 是 Google 的 fcm.googleapis.com）
   - p256dh、auth：加密用的金鑰，只有那支手機解得開
3. 前端把訂閱資料送到 /api/push/subscribe，我們存進 push_subscriptions 資料表
4. 好友傳訊息時，伺服器用 pywebpush 把一小段加密過的 JSON 送到 endpoint
5. 手機收到後叫醒 static/sw.js，由它顯示系統通知（app 關著也會）

VAPID 金鑰：證明推播是「我們的伺服器」送的。產生方式：python tools/make_vapid_keys.py，
結果貼進 .env 的 VAPID_PUBLIC_KEY、VAPID_PRIVATE_KEY。沒設定時推播功能整個關閉，網站照常運作。
"""
import json
import logging
import sqlite3
from pathlib import Path
from urllib.parse import urlparse

import i18n

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# 規則（要調整就改這裡）
# ------------------------------------------------------------------
MAX_SUBSCRIPTIONS_PER_USER = 10   # 一個帳號最多幾台裝置（超過就刪掉最舊的）
COOLDOWN_SECONDS = 120            # 同一位好友連續傳訊息時，這段時間內只通知第一則，手機才不會一直響
SEND_TIMEOUT_SECONDS = 5          # 連推播服務最多等幾秒（連不上也不能讓「送訊息」卡住）
MAX_ENDPOINT_LENGTH = 1000

# 只接受這些推播服務的網址。
# 原因：伺服器會照 endpoint 送出請求，如果什麼網址都收，壞人可以填一個內部網址，
# 借我們的伺服器去連不該連的地方（這種攻擊叫 SSRF）。
# 注意：PythonAnywhere 免費帳號只連得到白名單上的網站，目前只確定 Google（Android、Chrome）連得到
ALLOWED_PUSH_HOSTS = (
    "fcm.googleapis.com",                 # Android、Chrome、Edge（部分）
    "updates.push.services.mozilla.com",  # Firefox
    ".push.apple.com",                    # iPhone、Mac Safari（開頭有點 = 這個網域底下的都可以）
    ".notify.windows.com",                # Windows 上的 Edge
)


class PushError(ValueError):
    """訂閱資料不正確時使用（例如網址不是推播服務、缺少金鑰）。"""


def _connect(database_path):
    connection = sqlite3.connect(str(database_path), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(database_path):
    """建立 push_subscriptions 資料表；已存在時不會清除資料。要在 users 資料表建立之後呼叫。"""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = _connect(path)
    try:
        # endpoint 是 UNIQUE：同一支手機只會有一筆。
        # 換另一個帳號在同一支手機開啟通知時，這筆會改成新帳號的（見 save_subscription）
        # lang：訂閱時的語言。推播是在「傳訊息的人」的請求裡送出的，
        # 那時讀到的 cookie 是對方的語言，所以要先記下收通知的人用什麼語言
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                lang TEXT NOT NULL DEFAULT 'zh-Hant',
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user
                ON push_subscriptions (user_id);
            """
        )
        connection.commit()
    finally:
        connection.close()


def is_allowed_endpoint(endpoint):
    """endpoint 必須是 https，而且是 ALLOWED_PUSH_HOSTS 裡的推播服務。"""
    if not endpoint or len(endpoint) > MAX_ENDPOINT_LENGTH:
        return False
    try:
        parsed = urlparse(endpoint)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or parsed.port not in (None, 443):
        return False
    for allowed in ALLOWED_PUSH_HOSTS:
        if allowed.startswith("."):
            if host.endswith(allowed):
                return True
        elif host == allowed:
            return True
    return False


def _clean_key(value):
    """p256dh、auth 是 base64url 文字（只有英數字、-、_）；不合格回傳空字串。"""
    value = (value or "").strip()
    if not value or len(value) > 200:
        return ""
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=")
    return value if all(ch in allowed for ch in value) else ""


def save_subscription(database_path, user_id, endpoint, p256dh, auth, lang):
    """存一筆訂閱。同一個 endpoint 已存在就更新（可能換了帳號或語言）。"""
    endpoint = (endpoint or "").strip()
    p256dh, auth = _clean_key(p256dh), _clean_key(auth)
    if not is_allowed_endpoint(endpoint):
        raise PushError(i18n.t("這個瀏覽器的推播服務不支援。"))
    if not p256dh or not auth:
        raise PushError(i18n.t("通知設定資料不完整，請重新開啟一次。"))
    lang = i18n.normalize_lang(lang)

    connection = _connect(database_path)
    try:
        # ON CONFLICT ... DO UPDATE：endpoint 已經存在時，改成更新那一筆（叫做 UPSERT）
        connection.execute(
            "INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, lang) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(endpoint) DO UPDATE SET "
            "user_id = excluded.user_id, p256dh = excluded.p256dh, "
            "auth = excluded.auth, lang = excluded.lang",
            (user_id, endpoint, p256dh, auth, lang),
        )
        # 裝置太多時，刪掉最舊的幾筆（換手機、清掉瀏覽器資料都會留下沒用的訂閱）
        connection.execute(
            "DELETE FROM push_subscriptions WHERE user_id = ? AND id NOT IN ("
            "  SELECT id FROM push_subscriptions WHERE user_id = ? "
            "  ORDER BY id DESC LIMIT ?)",
            (user_id, user_id, MAX_SUBSCRIPTIONS_PER_USER),
        )
        connection.commit()
    finally:
        connection.close()


def delete_subscription(database_path, user_id, endpoint):
    """使用者關掉通知時呼叫：只刪自己的那筆。"""
    connection = _connect(database_path)
    try:
        connection.execute(
            "DELETE FROM push_subscriptions WHERE user_id = ? AND endpoint = ?",
            (user_id, (endpoint or "").strip()),
        )
        connection.commit()
    finally:
        connection.close()


def _subscriptions_of(connection, user_id):
    return connection.execute(
        "SELECT id, endpoint, p256dh, auth, lang FROM push_subscriptions WHERE user_id = ?",
        (user_id,),
    ).fetchall()


def _recently_notified(connection, sender_id, recipient_id):
    """COOLDOWN_SECONDS 內，這位好友是不是已經有「還沒讀」的訊息（不算剛送的這則）。

    有的話代表剛剛已經通知過了，這次就不再響。
    用 friend_messages 判斷，不另外記「上次通知時間」：對方一讀訊息，下一則就會再通知。
    """
    row = connection.execute(
        "SELECT COUNT(*) AS count FROM friend_messages "
        "WHERE sender_id = ? AND recipient_id = ? AND read_at IS NULL "
        "AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
        (sender_id, recipient_id, f"-{COOLDOWN_SECONDS} seconds"),
    ).fetchone()
    return row["count"] > 1   # 1 = 只有剛送的這則


def build_friend_message_payload(sender_display_name, sender_friend_code, lang):
    """組出要送給手機的內容（JSON 文字）。

    只放「誰傳了訊息」，不放訊息內容：推播會經過 Google 等公司的伺服器（雖然有加密），
    內容越少越好。tag 用好友代碼：同一位好友的通知會疊成一則，不會塞滿通知欄。
    """
    return json.dumps({
        "title": "NTHU EAT",
        "body": i18n.translate("{name} 傳了訊息給你", lang, name=sender_display_name),
        "url": f"/friends?tab=list&chat={sender_friend_code}",
        "tag": f"chat-{sender_friend_code}",
    }, ensure_ascii=False)


def _send_one(subscription, payload, vapid_private_key, vapid_subject):
    """送一則推播。回傳 True = 送出、False = 這個訂閱已失效（要刪掉）。其他錯誤會丟出例外。"""
    # 放在函式裡才 import：沒裝 pywebpush 時，網站其他功能照常運作
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={
                "endpoint": subscription["endpoint"],
                "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
            },
            data=payload,
            vapid_private_key=vapid_private_key,
            vapid_claims={"sub": vapid_subject},
            ttl=60 * 60,          # 手機沒開機時，推播服務最多幫忙保留 1 小時；太舊的訊息就不用通知了
            timeout=SEND_TIMEOUT_SECONDS,
        )
        return True
    except WebPushException as error:
        status = getattr(error.response, "status_code", None)
        if status in (404, 410):   # 404、410 = 使用者已取消訂閱或換了瀏覽器
            return False
        raise


def _send_to_users(database_path, user_ids, make_payload, vapid_private_key, vapid_subject):
    """把推播送到這些使用者的每一台裝置（好友訊息、群組通知共用）。

    make_payload(lang)：給一個語言代碼，回傳要送的內容（JSON 文字）。
    每台裝置用它自己開啟通知時的語言，所以同一則通知，中文使用者收到中文、英文使用者收到英文。
    推播失敗只記錄在 log，不會丟出例外：通知送不出去，不該讓原本的動作（送訊息、發起投票…）失敗。
    回傳實際送出的則數（測試用）。
    """
    if not vapid_private_key or not user_ids:
        return 0   # 沒設定 VAPID 金鑰 = 推播功能關閉
    sent = 0
    try:
        connection = _connect(database_path)
        try:
            subscriptions = []
            for user_id in user_ids:
                subscriptions.extend(_subscriptions_of(connection, user_id))
        finally:
            connection.close()

        expired = []
        for subscription in subscriptions:
            try:
                payload = make_payload(subscription["lang"])
                if _send_one(subscription, payload, vapid_private_key, vapid_subject):
                    sent += 1
                else:
                    expired.append(subscription["id"])
            except Exception:
                # 連不上推播服務、金鑰設錯等等：記下來給組員查，繼續送下一台
                logger.exception("推播送出失敗")

        if expired:
            connection = _connect(database_path)
            try:
                connection.executemany(
                    "DELETE FROM push_subscriptions WHERE id = ?",
                    [(subscription_id,) for subscription_id in expired],
                )
                connection.commit()
            finally:
                connection.close()
    except sqlite3.Error:
        logger.exception("推播時無法存取使用者資料庫")
    return sent


def user_id_by_friend_code(database_path, friend_code):
    """用好友代碼找使用者 id（不分大小寫）；找不到回傳 None。"""
    connection = _connect(database_path)
    try:
        row = connection.execute(
            "SELECT id FROM users WHERE friend_code = ? COLLATE NOCASE",
            ((friend_code or "").strip().upper(),),
        ).fetchone()
        return row["id"] if row else None
    finally:
        connection.close()


def notify_friend_message(database_path, sender, friend_code, vapid_private_key, vapid_subject):
    """好友傳訊息後呼叫：通知收訊息的人的每一台裝置。

    sender：傳訊息的人（g.current_user）。friend_code：收訊息的人的好友代碼。
    """
    if not vapid_private_key:
        return 0
    try:
        connection = _connect(database_path)
        try:
            recipient = connection.execute(
                "SELECT id FROM users WHERE friend_code = ? COLLATE NOCASE",
                ((friend_code or "").strip().upper(),),
            ).fetchone()
            if recipient is None or _recently_notified(connection, sender["id"], recipient["id"]):
                return 0
        finally:
            connection.close()
    except sqlite3.Error:
        logger.exception("推播時無法存取使用者資料庫")
        return 0
    return _send_to_users(
        database_path, [recipient["id"]],
        lambda lang: build_friend_message_payload(sender["display_name"], sender["friend_code"], lang),
        vapid_private_key, vapid_subject,
    )


# ------------------------------------------------------------------
# 群組通知：被邀請進群組、發起投票、投票結束
# 句子跟 🔔 通知列表用同一句（room_service.notification_text），翻譯檔已經有了
# ------------------------------------------------------------------
ROOM_EVENTS = {
    # 種類: (通知句子, 點了要打開的網址)；{room_id} 會換成群組代號
    "room_invite": ("{room} 收到一則房間邀請", "/rooms"),   # 在群組列表接受或婉拒邀請
    "poll_started": ("{room} 開啟了一個投票 {title}", "/rooms/{room_id}"),
    "poll_closed": ("{room} 的投票 {title} 已結束", "/rooms/{room_id}"),
}


def build_room_payload(kind, room_id, room_name, poll_title, lang, poll_id=None):
    """組出群組通知的推播內容（JSON 文字）。群組名稱、投票標題是使用者取的，不翻譯。

    poll_id：投票的通知要給，一個群組可以同時有好幾個投票，
    有了它，每個投票的通知才不會互相蓋掉，點開也會直接跳到那個投票（網址的 #poll-代號）。
    """
    sentence, url = ROOM_EVENTS[kind]
    url = url.format(room_id=room_id)
    tag = f"{kind}-{room_id}"
    if poll_id is not None:
        url += f"#poll-{poll_id}"
        tag += f"-{poll_id}"
    return json.dumps({
        "title": "NTHU EAT",
        "body": i18n.translate(sentence, lang, room=room_name, title=poll_title or ""),
        "url": url,
        # 同一個群組、同一個投票的同一種通知疊成一則
        "tag": tag,
    }, ensure_ascii=False)


def notify_room_event(database_path, kind, room_id, user_ids, room_name, poll_title,
                      vapid_private_key, vapid_subject, actor_id=None, poll_id=None):
    """群組事件發生後呼叫：推播給 user_ids 裡的人，但不推給做這件事的人（actor_id）。

    例：成員發起投票，其他成員收到「（群組） 開啟了一個投票 （標題）」，發起的人自己不會收到。
    """
    targets = [user_id for user_id in user_ids if user_id != actor_id]
    return _send_to_users(
        database_path, targets,
        lambda lang: build_room_payload(kind, room_id, room_name, poll_title, lang, poll_id),
        vapid_private_key, vapid_subject,
    )
