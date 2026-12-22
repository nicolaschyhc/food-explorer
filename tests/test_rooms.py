import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import app as food_app
import auth_service
import room_service


class RoomRoutesTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = os.path.join(self.temp_dir.name, "users.sqlite3")
        self.database_path_patch = patch(
            "app.config.auth_database_path", return_value=self.database_path
        )
        self.database_path_patch.start()
        auth_service.init_db(self.database_path)
        room_service.init_db(self.database_path)
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")

    def tearDown(self):
        self.database_path_patch.stop()
        self.temp_dir.cleanup()

    def _client(self):
        return food_app.app.test_client()

    def _create_user(self, username, display_name):
        return auth_service.register_user(
            self.database_path, username, display_name, "safePass123"
        )

    def _login(self, client, user):
        client.get("/login")
        with client.session_transaction() as browser_session:
            token = browser_session["_csrf_token"]
        response = client.post(
            "/login",
            data={
                "csrf_token": token,
                "username": user["username"],
                "password": "safePass123",
            },
        )
        self.assertEqual(response.status_code, 302)

    def _csrf(self, client, path):
        client.get(path)
        with client.session_transaction() as browser_session:
            return browser_session["_csrf_token"]

    def _make_friends(self, sender, recipient):
        auth_service.send_friend_request(
            self.database_path, sender["id"], recipient["friend_code"]
        )
        connection = sqlite3.connect(self.database_path)
        try:
            request_row = connection.execute(
                "SELECT id FROM friend_requests "
                "WHERE sender_id = ? AND recipient_id = ?",
                (sender["id"], recipient["id"]),
            ).fetchone()
        finally:
            connection.close()
        auth_service.respond_to_friend_request(
            self.database_path, request_row[0], recipient["id"], True
        )

    def test_guest_and_member_permissions(self):
        host = self._create_user("hostUser", "主辦人")
        guest = self._create_user("guestUser", "訪客")
        client = self._client()
        self.assertIn("尚未登入", client.get("/rooms").get_data(as_text=True))
        self._login(client, host)

        room_id = room_service.create_room(
            self.database_path, host["id"], "午餐房"
        )
        page = client.get(f"/rooms/{room_id}")
        self.assertEqual(page.status_code, 200)
        self.assertIn("午餐房", page.get_data(as_text=True))

        guest_client = self._client()
        self._login(guest_client, guest)
        denied = guest_client.get(f"/rooms/{room_id}")
        self.assertIn("/rooms", denied.headers["Location"])

        denied_close = guest_client.post(
            f"/rooms/{room_id}/poll/999/close",
            data={"csrf_token": self._csrf(guest_client, "/rooms")},
        )
        self.assertEqual(denied_close.status_code, 302)

    def test_friend_room_invite_accepts_member(self):
        host = self._create_user("hostTwo", "房主")
        friend = self._create_user("friendTwo", "好友")
        self._make_friends(host, friend)
        host_client = self._client()
        self._login(host_client, host)
        room_id = room_service.create_room(
            self.database_path, host["id"], "投票房"
        )
        invite = host_client.post(
            f"/rooms/{room_id}",
            data={
                "csrf_token": self._csrf(host_client, f"/rooms/{room_id}"),
                "action": "invite",
                "friend_code": friend["friend_code"],
            },
        )
        self.assertEqual(invite.status_code, 302)

        friend_client = self._client()
        self._login(friend_client, friend)
        pending = room_service.get_rooms(
            self.database_path, friend["id"]
        )[1]
        self.assertEqual(pending[0]["room_name"], "投票房")
        accept = friend_client.post(
            "/rooms",
            data={
                "csrf_token": self._csrf(friend_client, "/rooms"),
                "action": "accept_invite",
                "invite_id": pending[0]["id"],
            },
        )
        self.assertEqual(accept.status_code, 302)
        member_page = friend_client.get(f"/rooms/{room_id}")
        self.assertIn("投票房", member_page.get_data(as_text=True))

    def test_poll_vote_change_close_and_close_block(self):
        host = self._create_user("hostThree", "房主三")
        member = self._create_user("memberThree", "成員三")
        self._make_friends(host, member)
        host_client = self._client()
        self._login(host_client, host)
        room_id = room_service.create_room(
            self.database_path, host["id"], "晚餐投票"
        )
        poll_id = room_service.create_poll(
            self.database_path, room_id, host["id"],
            "今晚吃什麼", "23:00", "校內晚餐", [1, 2]
        )
        connection = sqlite3.connect(self.database_path)
        try:
            option_rows = connection.execute(
                "SELECT id FROM poll_options WHERE poll_id = ? ORDER BY id",
                (poll_id,),
            ).fetchall()
        finally:
            connection.close()

        csrf = self._csrf(host_client, f"/rooms/{room_id}")
        vote = host_client.post(
            f"/rooms/{room_id}/poll/{poll_id}/vote",
            data={
                "csrf_token": csrf,
                "option_id": option_rows[0][0],
                "choice": "approve",
            },
        )
        self.assertTrue(vote.get_json()["success"])
        changed = host_client.post(
            f"/rooms/{room_id}/poll/{poll_id}/vote",
            data={
                "csrf_token": csrf,
                "option_id": option_rows[0][0],
                "choice": "reject",
            },
        )
        self.assertTrue(changed.get_json()["success"])
        close = host_client.post(
            f"/rooms/{room_id}/poll/{poll_id}/close",
            data={"csrf_token": self._csrf(host_client, f"/rooms/{room_id}")},
        )
        self.assertEqual(close.status_code, 302)

        blocked = host_client.post(
            f"/rooms/{room_id}/poll/{poll_id}/vote",
            data={
                "csrf_token": self._csrf(host_client, f"/rooms/{room_id}"),
                "option_id": option_rows[0][0],
                "choice": "approve",
            },
        )
        self.assertFalse(blocked.get_json()["success"])

    def test_room_limit_blocks_twentieth_addition(self):
        host = self._create_user("hostLimit", "限額房主")
        room_id = room_service.create_room(
            self.database_path, host["id"], "滿員房"
        )
        connection = sqlite3.connect(self.database_path)
        try:
            for index in range(19):
                cursor = connection.execute(
                    "INSERT INTO users "
                    "(username, password_hash, display_name, friend_code, is_guest) "
                    "VALUES (?, ?, ?, ?, 0)",
                    (
                        f"userLimit{index}",
                        "unused",
                        f"成員{index}",
                        f"L{index:05d}",
                    ),
                )
                connection.execute(
                    "INSERT INTO room_members (room_id, user_id) VALUES (?, ?)",
                    (room_id, cursor.lastrowid),
                )
            connection.commit()
        finally:
            connection.close()

        data = room_service.get_room(
            self.database_path, room_id, host["id"]
        )
        self.assertEqual(len(data["members"]), 20)

        extra = self._create_user("extraLimit", "第21人")
        connection = sqlite3.connect(self.database_path)
        try:
            user_a, user_b = sorted((host["id"], extra["id"]))
            connection.execute(
                "INSERT INTO friendships (user_a_id, user_b_id) VALUES (?, ?)",
                (user_a, user_b),
            )
            connection.execute(
                "INSERT INTO room_invites (room_id, invitee_id, status) "
                "VALUES (?, ?, 'declined')",
                (room_id, extra["id"]),
            )
            invite_id = connection.execute(
                "SELECT id FROM room_invites WHERE room_id = ? AND invitee_id = ?",
                (room_id, extra["id"]),
            ).fetchone()[0]
            connection.execute(
                "UPDATE room_invites SET status = 'pending' WHERE id = ?",
                (invite_id,),
            )
            connection.commit()
        finally:
            connection.close()
        with self.assertRaises(room_service.RoomError) as raised:
            room_service.respond_room_invite(
                self.database_path, invite_id, extra["id"], True
            )
        self.assertIn("房間已滿", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
