import os
import tempfile
import unittest
from unittest.mock import patch

import app as food_app
import auth_service


class FriendsRoutesTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = os.path.join(self.temp_dir.name, "users.sqlite3")
        self.database_path_patch = patch(
            "app.config.auth_database_path", return_value=self.database_path
        )
        self.database_path_patch.start()
        auth_service.init_db(self.database_path)
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        self.database_path_patch.stop()
        self.temp_dir.cleanup()

    def _create_user(self, username, display_name):
        return auth_service.register_user(
            self.database_path, username, display_name, "safePass123"
        )

    def _csrf_token(self, client, path="/friends"):
        client.get(path)
        with client.session_transaction() as browser_session:
            return browser_session["_csrf_token"]

    def _login(self, client, user):
        token = self._csrf_token(client, "/login")
        response = client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": user["username"],
                "password": "safePass123",
            },
        )
        self.assertEqual(response.status_code, 302)

    def test_guest_sees_registration_prompt_and_cannot_update_presence(self):
        page = self.client.get("/friends")
        self.assertEqual(page.status_code, 200)
        self.assertIn("尚未登入", page.get_data(as_text=True))   # 介面改版 07：未登入卡片
        self.assertIn("/register", page.get_data(as_text=True))

        response = self.client.post("/api/presence")
        self.assertEqual(response.status_code, 401)

    def test_home_and_shared_menu_link_to_friends(self):
        response = self.client.get("/")
        html = response.get_data(as_text=True)
        self.assertIn('href="/friends"', html)
        self.assertIn('id="site-menu"', html)
        self.assertIn("找朋友", html)

    def test_search_supports_display_name_and_friend_code_without_username(self):
        self._create_user("privateLoginName", "胡敏君")
        current_user = self._create_user("currentUser", "目前使用者")
        self._login(self.client, current_user)

        by_name = self.client.get("/friends?tab=add&q=敏君")
        name_html = by_name.get_data(as_text=True)
        self.assertIn("胡敏君", name_html)
        self.assertIn("ID：", name_html)   # 介面改版：(ID:xxx) 改成小字「ID：xxx」
        self.assertNotIn("privateLoginName", name_html)

        friend = auth_service.search_users(
            self.database_path, current_user["id"], "胡敏君"
        )[0]
        by_code = self.client.get(
            f"/friends?tab=add&q={friend['friend_code']}"
        )
        self.assertIn("胡敏君", by_code.get_data(as_text=True))

    def test_invite_acceptance_and_presence_status(self):
        sender = self._create_user("senderUser", "邀請者")
        recipient = self._create_user("recipientUser", "接收者")
        self._login(self.client, sender)

        invite = self.client.post(
            "/friends?tab=add",
            data={
                "csrf_token": self._csrf_token(self.client, "/friends?tab=add"),
                "action": "send",
                "friend_code": recipient["friend_code"],
            },
        )
        self.assertEqual(invite.status_code, 302)
        requests = auth_service.get_friend_requests(
            self.database_path, recipient["id"]
        )
        self.assertEqual(requests[0]["display_name"], "邀請者")
        self.assertNotIn("username", requests[0])

        recipient_client = food_app.app.test_client()
        self._login(recipient_client, recipient)
        accept = recipient_client.post(
            "/friends?tab=requests",
            data={
                "csrf_token": self._csrf_token(
                    recipient_client, "/friends?tab=requests"
                ),
                "action": "accept",
                "request_id": requests[0]["id"],
            },
        )
        self.assertEqual(accept.status_code, 302)

        friend = auth_service.get_friends(self.database_path, sender["id"])[0]
        self.assertFalse(friend["is_online"])
        self.assertIn("friend-presence offline", self.client.get("/friends?tab=list").get_data(as_text=True))   # 介面改版：× 換成「離線」
        heartbeat = recipient_client.post(
            "/api/presence",
            data={"csrf_token": self._csrf_token(recipient_client)},
        )
        self.assertEqual(heartbeat.status_code, 200)
        friend = auth_service.get_friends(self.database_path, sender["id"])[0]
        self.assertTrue(friend["is_online"])
        self.assertIn("friend-presence online", self.client.get("/friends?tab=list").get_data(as_text=True))   # 介面改版：✓ 換成「在線」
        self.assertNotIn("username", friend)

    def test_presence_requires_csrf_token(self):
        user = self._create_user("csrfUser", "CSRF 測試")
        self._login(self.client, user)

        response = self.client.post("/api/presence")
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
