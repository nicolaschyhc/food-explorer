"""推播通知（push_service.py 與 /api/push 路由）的自動測試。

真的推播要連到 Google 的伺服器，測試時把 push_service._send_one 換成假的（mock），
只檢查「該不該送、送給誰、送什麼」。
"""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import app as food_app
import auth_service
import chat_service
import push_service
import room_service

FCM = "https://fcm.googleapis.com/fcm/send/abc123"
KEY = "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM"
AUTH = "tBHItJI5svbpez7KI4CCXg"


class PushTestBase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.temp_dir.name, "users.sqlite3")
        auth_service.init_db(self.db)
        room_service.init_db(self.db)
        chat_service.init_db(self.db)
        push_service.init_db(self.db)
        self.alice = auth_service.register_user(self.db, "alice", "小艾", "safePass123")
        self.bob = auth_service.register_user(self.db, "bob", "小柏", "safePass123")
        auth_service.send_friend_request(self.db, self.alice["id"], self.bob["friend_code"])
        request_id = auth_service.get_friend_requests(self.db, self.bob["id"])[0]["id"]
        auth_service.respond_to_friend_request(self.db, request_id, self.bob["id"], True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _subscriptions(self, user_id):
        connection = sqlite3.connect(self.db)
        rows = connection.execute(
            "SELECT endpoint, lang FROM push_subscriptions WHERE user_id = ?", (user_id,)
        ).fetchall()
        connection.close()
        return rows

    def _age_messages(self, modifier):
        connection = sqlite3.connect(self.db)
        connection.execute(
            "UPDATE friend_messages SET created_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
            (modifier,),
        )
        connection.commit()
        connection.close()


class EndpointTests(unittest.TestCase):
    def test_only_known_push_services_are_allowed(self):
        self.assertTrue(push_service.is_allowed_endpoint(FCM))
        self.assertTrue(push_service.is_allowed_endpoint("https://web.push.apple.com/QGuQ"))
        for bad in ("http://fcm.googleapis.com/x", "https://evil.com/x",
                    "https://fcm.googleapis.com.evil.com/x", "https://127.0.0.1/x",
                    "https://fcm.googleapis.com:8080/x", "", "not a url",
                    "https://evilpush.apple.com.example/x"):
            self.assertFalse(push_service.is_allowed_endpoint(bad), bad)


class SubscriptionTests(PushTestBase):
    def test_save_update_and_delete(self):
        push_service.save_subscription(self.db, self.bob["id"], FCM, KEY, AUTH, "zh-Hant")
        # 同一支手機再存一次（換成英文）→ 還是只有一筆
        push_service.save_subscription(self.db, self.bob["id"], FCM, KEY, AUTH, "en")
        self.assertEqual(self._subscriptions(self.bob["id"]), [(FCM, "en")])
        # 換成 alice 在同一支手機登入開啟 → 這筆改成 alice 的
        push_service.save_subscription(self.db, self.alice["id"], FCM, KEY, AUTH, "xx")
        self.assertEqual(self._subscriptions(self.bob["id"]), [])
        self.assertEqual(self._subscriptions(self.alice["id"]), [(FCM, "zh-Hant")])   # 亂填的語言當繁中
        # 別人不能刪掉 alice 的訂閱
        push_service.delete_subscription(self.db, self.bob["id"], FCM)
        self.assertEqual(len(self._subscriptions(self.alice["id"])), 1)
        push_service.delete_subscription(self.db, self.alice["id"], FCM)
        self.assertEqual(self._subscriptions(self.alice["id"]), [])

    def test_rejects_bad_data(self):
        with self.assertRaises(push_service.PushError):
            push_service.save_subscription(self.db, self.bob["id"], "https://evil.com/x", KEY, AUTH, "en")
        with self.assertRaises(push_service.PushError):
            push_service.save_subscription(self.db, self.bob["id"], FCM, "<script>", AUTH, "en")

    def test_keeps_only_newest_devices(self):
        for number in range(push_service.MAX_SUBSCRIPTIONS_PER_USER + 3):
            push_service.save_subscription(self.db, self.bob["id"], f"{FCM}{number}", KEY, AUTH, "en")
        rows = self._subscriptions(self.bob["id"])
        self.assertEqual(len(rows), push_service.MAX_SUBSCRIPTIONS_PER_USER)
        self.assertNotIn(f"{FCM}0", [row[0] for row in rows])


class NotifyTests(PushTestBase):
    def _send_from_alice(self):
        chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "invite_meal")
        return push_service.notify_friend_message(
            self.db, self.alice, self.bob["friend_code"], "private-key", "mailto:test@example.com"
        )

    def test_payload_uses_recipient_language_and_no_message_text(self):
        push_service.save_subscription(self.db, self.bob["id"], FCM, KEY, AUTH, "en")
        with patch("push_service._send_one", return_value=True) as fake_send:
            self.assertEqual(self._send_from_alice(), 1)
        payload = json.loads(fake_send.call_args[0][1])
        self.assertEqual(payload["body"], "小艾 sent you a message")
        self.assertEqual(payload["url"], f"/friends?tab=list&chat={self.alice['friend_code']}")
        self.assertNotIn("要一起吃飯嗎", json.dumps(payload, ensure_ascii=False))

    def test_cooldown_while_unread_then_notifies_again(self):
        push_service.save_subscription(self.db, self.bob["id"], FCM, KEY, AUTH, "zh-Hant")
        with patch("push_service._send_one", return_value=True) as fake_send:
            self.assertEqual(self._send_from_alice(), 1)
            self._age_messages("-10 seconds")          # 避開聊天的防洗版
            self.assertEqual(self._send_from_alice(), 0)   # 第一則還沒讀 → 不再響
            # bob 讀了訊息之後，下一則要再通知
            chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
            self._age_messages("-10 seconds")
            self.assertEqual(self._send_from_alice(), 1)
        self.assertEqual(fake_send.call_count, 2)

    def test_expired_subscription_is_deleted_and_errors_do_not_raise(self):
        push_service.save_subscription(self.db, self.bob["id"], FCM, KEY, AUTH, "zh-Hant")
        with patch("push_service._send_one", side_effect=RuntimeError("網路斷了")):
            self.assertEqual(self._send_from_alice(), 0)   # 出錯只記 log，不丟例外
        self.assertEqual(len(self._subscriptions(self.bob["id"])), 1)
        chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
        self._age_messages("-10 seconds")
        with patch("push_service._send_one", return_value=False):   # 推播服務說訂閱已失效
            self._send_from_alice()
        self.assertEqual(self._subscriptions(self.bob["id"]), [])

    def test_no_keys_means_disabled(self):
        push_service.save_subscription(self.db, self.bob["id"], FCM, KEY, AUTH, "zh-Hant")
        with patch("push_service._send_one") as fake_send:
            self.assertEqual(
                push_service.notify_friend_message(self.db, self.alice, self.bob["friend_code"], "", "x"), 0
            )
        fake_send.assert_not_called()


class PushRouteTests(PushTestBase):
    def setUp(self):
        super().setUp()
        self.patches = [
            patch("app.config.auth_database_path", return_value=self.db),
            patch("app.config.vapid_public_key", return_value=KEY),
            patch("app.config.vapid_private_key", return_value="private-key"),
        ]
        for item in self.patches:
            item.start()
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        super().tearDown()

    def _login(self, user):
        self.client.get("/login")
        with self.client.session_transaction() as browser_session:
            token = browser_session["_csrf_token"]
        self.client.post("/login", data={"csrf_token": token, "username": user["username"],
                                         "password": "safePass123"})
        self.client.get("/profile")
        with self.client.session_transaction() as browser_session:
            return browser_session["_csrf_token"]

    def test_requires_login_and_csrf(self):
        data = {"endpoint": FCM, "p256dh": KEY, "auth": AUTH}
        self.assertEqual(self.client.post("/api/push/subscribe", data=data).status_code, 401)
        self._login(self.bob)
        self.assertEqual(self.client.post("/api/push/subscribe", data=data).status_code, 400)

    def test_profile_shows_toggle_and_subscribe_flow(self):
        token = self._login(self.bob)
        page = self.client.get("/profile").get_data(as_text=True)
        self.assertIn("data-push-setting", page)
        self.client.set_cookie("lang", "en")
        response = self.client.post("/api/push/subscribe",
                                    data={"csrf_token": token, "endpoint": FCM, "p256dh": KEY, "auth": AUTH})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._subscriptions(self.bob["id"]), [(FCM, "en")])
        bad = self.client.post("/api/push/subscribe",
                               data={"csrf_token": token, "endpoint": "https://evil.com/", "p256dh": KEY, "auth": AUTH})
        self.assertEqual(bad.status_code, 400)
        self.client.post("/api/push/unsubscribe", data={"csrf_token": token, "endpoint": FCM})
        self.assertEqual(self._subscriptions(self.bob["id"]), [])

    def test_sending_chat_triggers_push(self):
        push_service.save_subscription(self.db, self.bob["id"], FCM, KEY, AUTH, "zh-Hant")
        token = self._login(self.alice)
        with patch("push_service._send_one", return_value=True) as fake_send:
            response = self.client.post(f"/api/chat/{self.bob['friend_code']}",
                                        data={"csrf_token": token, "message_key": "reply_yes"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_send.call_count, 1)
        self.assertEqual(json.loads(fake_send.call_args[0][1])["body"], "小艾 傳了訊息給你")

    def test_toggle_hidden_without_keys(self):
        with patch("app.config.vapid_public_key", return_value=""):
            self._login(self.bob)
            page = self.client.get("/profile").get_data(as_text=True)
        self.assertNotIn("data-push-setting", page)


if __name__ == "__main__":
    unittest.main()
