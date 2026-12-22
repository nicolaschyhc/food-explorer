"""好友對話（chat_service.py 與 /api/chat 路由）的自動測試。"""
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

import app as food_app
import auth_service
import chat_service
import room_service


class ChatTestBase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.temp_dir.name, "users.sqlite3")
        auth_service.init_db(self.db)
        room_service.init_db(self.db)
        chat_service.init_db(self.db)
        self.alice = self._user("alice", "小艾")
        self.bob = self._user("bob", "小柏")
        self.carol = self._user("carol", "小卡")   # 不是任何人的好友
        self._make_friends(self.alice, self.bob)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _user(self, username, display_name):
        return auth_service.register_user(self.db, username, display_name, "safePass123")

    def _make_friends(self, a, b):
        auth_service.send_friend_request(self.db, a["id"], b["friend_code"])
        request_id = auth_service.get_friend_requests(self.db, b["id"])[0]["id"]
        auth_service.respond_to_friend_request(self.db, request_id, b["id"], True)

    def _age_messages(self, modifier="-61 seconds"):
        """把現有訊息的時間往前調，測試時才不會被防洗版擋住。"""
        connection = sqlite3.connect(self.db)
        connection.execute(
            "UPDATE friend_messages SET created_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now', ?)",
            (modifier,),
        )
        connection.commit()
        connection.close()


class ChatServiceTests(ChatTestBase):
    def test_friends_can_send_and_read_with_unread_counts(self):
        sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "invite_meal")
        self.assertTrue(sent["mine"])
        self.assertEqual(sent["text"], "要一起吃飯嗎？")

        summary = chat_service.get_unread_summary(self.db, self.bob["id"])
        self.assertEqual(summary[0]["display_name"], "小艾")
        self.assertEqual(summary[0]["count"], 1)
        self.assertNotIn("username", summary[0])

        friend, messages = chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
        self.assertEqual(friend["display_name"], "小艾")
        self.assertEqual(len(messages), 1)
        self.assertFalse(messages[0]["mine"])
        # 讀過之後未讀數歸零
        self.assertEqual(chat_service.get_unread_summary(self.db, self.bob["id"]), [])

    def test_non_friends_cannot_send_or_read(self):
        with self.assertRaises(chat_service.ChatError):
            chat_service.send_message(self.db, self.carol["id"], self.alice["friend_code"], "reply_yes")
        with self.assertRaises(chat_service.ChatError):
            chat_service.get_conversation(self.db, self.carol["id"], self.alice["friend_code"])
        with self.assertRaises(chat_service.ChatError):
            chat_service.send_message(self.db, self.alice["id"], "ZZZZZZ", "reply_yes")

    def test_only_listed_keys_are_accepted(self):
        with self.assertRaises(chat_service.ChatError):
            chat_service.send_message(
                self.db, self.alice["id"], self.bob["friend_code"], "<script>alert(1)</script>"
            )
        sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "emoji_yum")
        self.assertEqual(sent["kind"], "emoji")

    def test_recommend_shop_needs_shop_and_keeps_name(self):
        with self.assertRaises(chat_service.ChatError):
            chat_service.send_message(
                self.db, self.alice["id"], self.bob["friend_code"], chat_service.RECOMMEND_SHOP_KEY
            )
        sent = chat_service.send_message(
            self.db, self.alice["id"], self.bob["friend_code"],
            chat_service.RECOMMEND_SHOP_KEY, 7, "水木小吃部",
        )
        self.assertEqual(sent["kind"], "shop")
        self.assertEqual((sent["shop_id"], sent["shop_name"]), (7, "水木小吃部"))

    def test_normal_message_ignores_shop(self):
        sent = chat_service.send_message(
            self.db, self.alice["id"], self.bob["friend_code"], "reply_yes", 7, "水木小吃部"
        )
        self.assertNotIn("shop_id", sent)

    def test_rate_limits(self):
        chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "reply_yes")
        with self.assertRaises(chat_service.ChatError):
            chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "reply_yes")

        # 一分鐘內最多 MAX_MESSAGES_PER_MINUTE 則
        connection = sqlite3.connect(self.db)
        connection.executemany(
            "INSERT INTO friend_messages (sender_id, recipient_id, message_key, created_at) "
            "VALUES (?, ?, 'reply_yes', strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-30 seconds'))",
            [(self.alice["id"], self.bob["id"])] * chat_service.MAX_MESSAGES_PER_MINUTE,
        )
        connection.execute(
            "UPDATE friend_messages SET created_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-30 seconds')"
        )
        connection.commit()
        connection.close()
        with self.assertRaises(chat_service.ChatError) as error:
            chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "reply_yes")
        self.assertIn("一分鐘", str(error.exception))

    def test_after_id_only_returns_newer_messages(self):
        first = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "reply_yes")
        self._age_messages()
        second = chat_service.send_message(self.db, self.bob["id"], self.alice["friend_code"], "reply_no")
        _, messages = chat_service.get_conversation(
            self.db, self.alice["id"], self.bob["friend_code"], after_id=first["id"]
        )
        self.assertEqual([m["id"] for m in messages], [second["id"]])

    def test_messages_older_than_30_days_are_hidden_and_deleted(self):
        chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "reply_yes")
        self._age_messages("-31 days")
        _, messages = chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
        self.assertEqual(messages, [])
        self.assertEqual(chat_service.get_unread_summary(self.db, self.bob["id"]), [])

        chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "reply_no")
        connection = sqlite3.connect(self.db)
        count = connection.execute("SELECT COUNT(*) FROM friend_messages").fetchone()[0]
        connection.close()
        self.assertEqual(count, 1)   # 舊的那則已被刪掉

    def test_removed_option_shows_placeholder(self):
        connection = sqlite3.connect(self.db)
        connection.execute(
            "INSERT INTO friend_messages (sender_id, recipient_id, message_key) VALUES (?, ?, 'old_key')",
            (self.alice["id"], self.bob["id"]),
        )
        connection.commit()
        connection.close()
        _, messages = chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
        self.assertEqual(messages[0]["text"], "（此訊息已無法顯示）")


class ChatRouteTests(ChatTestBase):
    def setUp(self):
        super().setUp()
        self.path_patch = patch("app.config.auth_database_path", return_value=self.db)
        self.path_patch.start()
        shops = pd.DataFrame([{"shop_id": 7, "name": "水木小吃部"}, {"shop_id": 8, "name": "風雲樓"}])
        self.shops_patch = patch("app.load_restaurants", return_value=shops)
        self.shops_patch.start()
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        self.shops_patch.stop()
        self.path_patch.stop()
        super().tearDown()

    def _login(self, user):
        self.client.get("/login")
        with self.client.session_transaction() as browser_session:
            token = browser_session["_csrf_token"]
        response = self.client.post(
            "/login",
            data={"csrf_token": token, "username": user["username"], "password": "safePass123"},
        )
        self.assertEqual(response.status_code, 302)
        # 登入後會換一組新的 CSRF token，要重新拿
        self.client.get("/friends")
        with self.client.session_transaction() as browser_session:
            return browser_session["_csrf_token"]

    def test_requires_login(self):
        self.assertEqual(self.client.get(f"/api/chat/{self.bob['friend_code']}").status_code, 401)
        self.assertEqual(self.client.get("/api/chat/shops").status_code, 401)

    def test_post_requires_csrf(self):
        self._login(self.alice)
        response = self.client.post(
            f"/api/chat/{self.bob['friend_code']}", data={"message_key": "reply_yes"}
        )
        self.assertEqual(response.status_code, 400)

    def test_send_read_and_no_store(self):
        token = self._login(self.alice)
        response = self.client.post(
            f"/api/chat/{self.bob['friend_code']}",
            data={"csrf_token": token, "message_key": "invite_meal"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        response = self.client.get(f"/api/chat/{self.bob['friend_code']}")
        self.assertEqual(response.get_json()["messages"][0]["text"], "要一起吃飯嗎？")

    def test_recommend_shop_checks_shop_exists(self):
        token = self._login(self.alice)
        url = f"/api/chat/{self.bob['friend_code']}"
        key = chat_service.RECOMMEND_SHOP_KEY
        bad = self.client.post(url, data={"csrf_token": token, "message_key": key, "shop_id": "999"})
        self.assertEqual(bad.status_code, 400)
        good = self.client.post(url, data={"csrf_token": token, "message_key": key, "shop_id": "7"})
        self.assertEqual(good.get_json()["sent"]["shop_name"], "水木小吃部")

    def test_shop_list(self):
        self._login(self.alice)
        shops = self.client.get("/api/chat/shops").get_json()["shops"]
        self.assertEqual(shops, [{"id": 7, "name": "水木小吃部"}, {"id": 8, "name": "風雲樓"}])

    def test_friend_list_and_bell_show_unread(self):
        chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "reply_yes")
        self._login(self.bob)

        html = self.client.get("/friends?tab=list").get_data(as_text=True)
        self.assertIn("data-chat-open", html)
        self.assertIn("data-chat-unread", html)
        self.assertIn("要一起吃飯嗎？", html)    # 選項按鈕
        self.assertIn("😋", html)                # 表情列表
        self.assertIn("/static/chat.js", html)

        result = self.client.get("/api/notifications").get_json()
        self.assertEqual(result["unread"], 1)
        self.assertEqual(result["chats"][0]["display_name"], "小艾")


if __name__ == "__main__":
    unittest.main()
