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

    def test_option_keys_are_unique_and_not_time_keys(self):
        # 代號重複的話，後面那句會蓋掉前面那句；time_ 開頭是留給時間軸的
        keys = [key for _, options in chat_service.QUICK_MESSAGE_GROUPS for key, _, _ in options]
        keys += [key for key, _ in chat_service.EMOJI_MESSAGES]
        keys += [key for answers in chat_service.ASK_MESSAGES.values() for key, _ in answers]
        self.assertEqual(len(keys), len(set(keys)))
        reserved = (chat_service.TIME_KEY_PREFIX, chat_service.DORM_KEY_PREFIX, chat_service.DEPT_KEY_PREFIX)
        self.assertFalse([key for key in keys if key.startswith(reserved)])

    def test_dorm_and_department_messages(self):
        sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "dorm_義齋")
        self.assertEqual(sent["text"], "義齋樓下見")
        self._age_messages()
        sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "dept_台達館")
        self.assertEqual(sent["text"], "台達館門口見")
        # 名單裡沒有的建築、或把句子塞進代號，都不接受
        for key in ["dorm_不存在齋", "dorm_", "dept_<b>x</b>", "dorm_義齋樓下見"]:
            with self.subTest(key=key), self.assertRaises(chat_service.ChatError):
                chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], key)

    def test_place_names_stay_chinese_in_english(self):
        with food_app.app.test_request_context(headers={"Cookie": "lang=en"}):
            sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "dorm_鳴鳳樓")
        self.assertEqual(sent["text"], "Meet outside 鳴鳳樓")

    def test_link_message_has_link(self):
        sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "go_wheel")
        self.assertEqual((sent["kind"], sent["link_url"], sent["link_text"]), ("link", "/dice", "打開轉盤"))

    def test_ask_message_has_answers_and_invite(self):
        sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "ask_more")
        self.assertEqual(sent["kind"], "ask")
        self.assertEqual([a["key"] for a in sent["answers"]], ["ask_more_yes", "ask_more_no"])
        reply = chat_service.send_message(
            self.db, self.bob["id"], self.alice["friend_code"], chat_service.PICK_FRIEND_AFTER_KEY
        )
        self.assertEqual((reply["text"], reply["key"]), ("要！", "ask_more_yes"))
        # 選好友後送出的邀請：也是問題，對方可以回答「我要去！」
        self._age_messages()
        invite = chat_service.send_message(
            self.db, self.alice["id"], self.bob["friend_code"], chat_service.INVITE_GROUP_KEY
        )
        self.assertEqual(invite["text"], chat_service.INVITE_GROUP_TEXT)
        self.assertEqual(invite["answers"][0]["key"], "join_yes")
        # 揪人也只能傳給好友
        with self.assertRaises(chat_service.ChatError):
            chat_service.send_message(
                self.db, self.alice["id"], self.carol["friend_code"], chat_service.INVITE_GROUP_KEY
            )

    def test_custom_time_message(self):
        # 時間軸自選的時間：代號 time_HHMM，顯示「HH:MM 可以嗎？」
        sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "time_1215")
        self.assertEqual((sent["kind"], sent["text"]), ("text", "12:15 可以嗎？"))
        _, messages = chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
        self.assertEqual(messages[0]["text"], "12:15 可以嗎？")

    def test_old_fixed_time_messages_still_show(self):
        # 以前的固定選項（time_1130 等）不在選單裡了，但舊訊息要照樣看得懂
        connection = sqlite3.connect(self.db)
        connection.execute(
            "INSERT INTO friend_messages (sender_id, recipient_id, message_key) VALUES (?, ?, 'time_1130')",
            (self.alice["id"], self.bob["id"]),
        )
        connection.commit()
        connection.close()
        _, messages = chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
        self.assertEqual(messages[0]["text"], "11:30 可以嗎？")

    def test_invalid_times_are_rejected(self):
        for key in ["time_2400", "time_1260", "time_1213", "time_123", "time_12:15", "time_abcd", "time_"]:
            with self.subTest(key=key), self.assertRaises(chat_service.ChatError):
                chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], key)

    def test_time_message_in_english(self):
        with food_app.app.test_request_context(headers={"Cookie": "lang=en"}):
            sent = chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "time_1805")
        self.assertEqual(sent["text"], "18:05 work for you?")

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
        # 時間改成時間軸：有「選時間…」和滑桿，沒有固定的 11:30 選項
        self.assertIn('data-open-sheet="chat-sheet-time"', html)
        self.assertIn('data-chat-time-range', html)
        self.assertNotIn('data-message-key="time_1130"', html)
        # 精簡／完整切換、宿舍、系館、揪人選單
        self.assertIn('data-chat-mode="full"', html)
        self.assertIn('data-message-key="dorm_掬月齋"', html)
        self.assertIn('data-open-sheet="chat-sheet-dept"', html)
        self.assertIn('id="chat-sheet-friends"', html)
        # 完整版才有的句子會標 data-full-only；精簡版的不會
        self.assertIn('data-message-key="common_yay" data-full-only', html)
        self.assertNotIn('data-message-key="reply_yes" data-full-only', html)

        result = self.client.get("/api/notifications").get_json()
        self.assertEqual(result["unread"], 1)
        self.assertEqual(result["chats"][0]["display_name"], "小艾")


if __name__ == "__main__":
    unittest.main()
