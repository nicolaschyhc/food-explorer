import os
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import auth_service
import app as food_app
import config
from werkzeug.security import check_password_hash


class AuthRoutesTestCase(unittest.TestCase):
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

    def _csrf_token(self, path="/login"):
        self.client.get(path)
        with self.client.session_transaction() as browser_session:
            return browser_session["_csrf_token"]

    def _create_user(self, username="tester"):
        return auth_service.register_user(
            self.database_path, username, "測試同學", "safePass123"
        )

    def test_registration_hashes_password_and_creates_friend_code(self):
        response = self.client.post(
            "/register",
            data={
                "csrf_token": self._csrf_token("/register"),
                "username": "newuser",
                "display_name": "新同學",
                "password": "safePass123",
                "confirm_password": "safePass123",
            },
        )

        self.assertEqual(response.status_code, 302)
        connection = sqlite3.connect(self.database_path)
        try:
            row = connection.execute(
                "SELECT password_hash, friend_code, is_guest, created_at "
                "FROM users WHERE username = ?",
                ("newuser",),
            ).fetchone()
        finally:
            connection.close()

        self.assertNotEqual(row[0], "safePass123")
        self.assertTrue(check_password_hash(row[0], "safePass123"))
        self.assertRegex(row[1], re.compile(r"^[A-Z0-9]{6}$"))
        self.assertEqual(row[2], 0)
        self.assertTrue(row[3])

    def test_duplicate_username_is_rejected_case_insensitively(self):
        self._create_user("Existing")
        response = self.client.post(
            "/register",
            data={
                "csrf_token": self._csrf_token("/register"),
                "username": "existing",
                "display_name": "另一位同學",
                "password": "safePass123",
                "confirm_password": "safePass123",
            },
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn("已被註冊", response.get_data(as_text=True))

    def test_registration_rejects_bad_username_password_and_confirmation(self):
        token = self._csrf_token("/register")
        invalid_forms = (
            ("a b", "safePass123", "safePass123", "newuser"),
            ("newuser", "short1", "short1", "newuser"),
            ("newuser", "safePass123", "different123", "newuser"),
        )
        for username, password, confirmation, display_name in invalid_forms:
            with self.subTest(username=username, password=password, confirmation=confirmation):
                response = self.client.post(
                    "/register",
                    data={
                        "csrf_token": token,
                        "username": username,
                        "display_name": display_name,
                        "password": password,
                        "confirm_password": confirmation,
                    },
                )
                self.assertEqual(response.status_code, 400)

    def test_login_errors_use_one_message_and_success_sets_persistent_session(self):
        self._create_user()
        token = self._csrf_token()
        wrong_username = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "missing", "password": "safePass123"},
        )
        wrong_password = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "tester", "password": "wrongPass123"},
        )
        self.assertEqual(wrong_username.status_code, 401)
        self.assertEqual(wrong_password.status_code, 401)
        self.assertIn("帳號或密碼錯誤", wrong_username.get_data(as_text=True))
        self.assertIn("帳號或密碼錯誤", wrong_password.get_data(as_text=True))

        success = self.client.post(
            "/login",
            data={"csrf_token": token, "username": "tester", "password": "safePass123"},
        )
        self.assertEqual(success.status_code, 302)
        cookie = success.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertIn("Expires=", cookie)
        self.assertEqual(
            food_app.app.permanent_session_lifetime.total_seconds(), 30 * 24 * 60 * 60
        )
        with self.client.session_transaction() as browser_session:
            self.assertTrue(browser_session.permanent)
            self.assertIn("user_id", browser_session)

    def test_auth_forms_support_ajax_and_reject_missing_csrf(self):
        invalid = self.client.post(
            "/login",
            data={"username": "tester", "password": "safePass123"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertFalse(invalid.get_json()["success"])

        register_token = self._csrf_token("/register")
        registration = self.client.post(
            "/register",
            data={
                "csrf_token": register_token,
                "username": "ajaxuser",
                "display_name": "Ajax 同學",
                "password": "safePass123",
                "confirm_password": "safePass123",
            },
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(registration.status_code, 200)
        self.assertTrue(registration.get_json()["success"])
        self.assertEqual(registration.get_json()["redirect"], "/login")

    def test_logout_clears_session_and_public_pages_remain_open(self):
        self._create_user()
        token = self._csrf_token()
        self.client.post(
            "/login",
            data={"csrf_token": token, "username": "tester", "password": "safePass123"},
        )
        home = self.client.get("/")
        # 介面改版：首頁右上角的「Profile」按鈕換成頭像（aria-label="開啟個人資料"）
        self.assertIn("開啟個人資料", home.get_data(as_text=True))

        with self.client.session_transaction() as browser_session:
            logout_token = browser_session["_csrf_token"]
        response = self.client.post("/logout", data={"csrf_token": logout_token})

        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn("user_id", browser_session)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/map").status_code, 200)

    def test_authenticated_user_is_redirected_away_from_auth_pages(self):
        self._create_user()
        token = self._csrf_token()
        self.client.post(
            "/login",
            data={"csrf_token": token, "username": "tester", "password": "safePass123"},
        )

        self.assertEqual(self.client.get("/login").status_code, 302)
        self.assertEqual(self.client.get("/register").status_code, 302)

    def test_profile_updates_display_name_and_password(self):
        self._create_user()
        login_token = self._csrf_token()
        self.client.post(
            "/login",
            data={"csrf_token": login_token, "username": "tester", "password": "safePass123"},
        )

        profile_token = self._csrf_token("/profile")
        name_response = self.client.post(
            "/profile",
            data={
                "csrf_token": profile_token,
                "action": "display_name",
                "display_name": "新顯示名稱",
            },
        )
        self.assertEqual(name_response.status_code, 302)
        profile_page = self.client.get("/profile")
        self.assertIn("新顯示名稱", profile_page.get_data(as_text=True))
        self.assertIn('data-password-toggle="current-password"', profile_page.get_data(as_text=True))
        self.assertIn('data-password-toggle="new-password"', profile_page.get_data(as_text=True))
        self.assertIn('data-password-toggle="confirm-new-password"', profile_page.get_data(as_text=True))

        password_response = self.client.post(
            "/profile",
            data={
                "csrf_token": profile_token,
                "action": "password",
                "current_password": "safePass123",
                "new_password": "newPass456",
                "confirm_password": "newPass456",
            },
        )
        self.assertEqual(password_response.status_code, 302)
        self.assertIsNotNone(
            auth_service.authenticate_user(
                self.database_path, "tester", "newPass456"
            )
        )


class AuthConfigTestCase(unittest.TestCase):
    def test_blank_database_path_uses_default_file(self):
        with patch.dict(os.environ, {"AUTH_DATABASE_PATH": ""}):
            self.assertEqual(
                config.auth_database_path(),
                config.BASE_DIR / "data" / "users.sqlite3",
            )


if __name__ == "__main__":
    unittest.main()
