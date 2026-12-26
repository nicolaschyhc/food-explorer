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

    def _join_room(self, room_id, host, user):
        """房主邀請好友 user，user 接受，變成房間成員。"""
        self._make_friends(host, user)
        room_service.invite_friend(self.database_path, room_id, host["id"], user["friend_code"])
        invite_id = room_service.get_rooms(self.database_path, user["id"])[1][0]["id"]
        room_service.respond_room_invite(self.database_path, invite_id, user["id"], True)

    def _polls_by_id(self, room_id, user):
        polls = room_service.get_room_polls(self.database_path, room_id, user["id"])
        return {poll["id"]: poll for poll in polls}

    def test_members_can_run_several_polls_at_once(self):
        host = self._create_user("hostFour", "房主四")
        alice = self._create_user("aliceFour", "成員甲")
        bob = self._create_user("bobFour", "成員乙")
        outsider = self._create_user("outFour", "路人")
        room_id = room_service.create_room(self.database_path, host["id"], "多投票房")
        self._join_room(room_id, host, alice)
        self._join_room(room_id, host, bob)

        # 一般成員可以發起，而且同一房間可以同時有好幾個進行中的投票
        alice_poll = room_service.create_poll(
            self.database_path, room_id, alice["id"], "午餐", "12:00", "", [1, 2])
        host_poll = room_service.create_poll(
            self.database_path, room_id, host["id"], "晚餐", "18:00", "", [3, 4])
        with self.assertRaises(room_service.RoomError):
            room_service.create_poll(
                self.database_path, room_id, outsider["id"], "我也要", "", "", [1])
        polls = self._polls_by_id(room_id, bob)
        self.assertEqual(polls[alice_poll]["status"], "active")
        self.assertEqual(polls[host_poll]["status"], "active")
        self.assertEqual(polls[alice_poll]["creator_name"], "成員甲")

        # 票數各自計算
        option_id = polls[alice_poll]["options"][0]["id"]
        room_service.cast_vote(self.database_path, room_id, alice_poll, option_id, bob["id"], "approve")
        polls = self._polls_by_id(room_id, bob)
        self.assertEqual(polls[alice_poll]["options"][0]["approve"], 1)
        self.assertEqual(polls[alice_poll]["voted_count"], 1)
        self.assertEqual(polls[host_poll]["voted_count"], 0)
        self.assertTrue(all(o["approve"] == 0 for o in polls[host_poll]["options"]))

        # 房間頁：成員看得到「發起投票」；終止按鈕只給發起人和房主
        bob_client = self._client()
        self._login(bob_client, bob)
        bob_page = bob_client.get(f"/rooms/{room_id}").get_data(as_text=True)
        self.assertIn(f"/rooms/{room_id}/poll/create", bob_page)
        self.assertNotIn(f"/poll/{alice_poll}/close", bob_page)
        alice_client = self._client()
        self._login(alice_client, alice)
        alice_page = alice_client.get(f"/rooms/{room_id}").get_data(as_text=True)
        self.assertIn(f"/poll/{alice_poll}/close", alice_page)
        self.assertNotIn(f"/poll/{host_poll}/close", alice_page)
        self.assertIn(f'id="poll-{alice_poll}"', alice_page)

        # 不是發起人也不是房主：不能終止
        bob_close = bob_client.post(
            f"/rooms/{room_id}/poll/{alice_poll}/close",
            data={"csrf_token": self._csrf(bob_client, f"/rooms/{room_id}")},
        )
        self.assertEqual(bob_close.status_code, 302)
        self.assertEqual(self._polls_by_id(room_id, bob)[alice_poll]["status"], "active")

        # 發起人終止自己的投票：推播帶正確的 poll_id，而且不影響另一個投票
        with patch("app.push_service.notify_room_event") as notify:
            alice_client.post(
                f"/rooms/{room_id}/poll/{alice_poll}/close",
                data={"csrf_token": self._csrf(alice_client, f"/rooms/{room_id}")},
            )
        self.assertEqual(notify.call_args.kwargs["poll_id"], alice_poll)
        self.assertEqual(notify.call_args.args[1], "poll_closed")
        polls = self._polls_by_id(room_id, bob)
        self.assertEqual(polls[alice_poll]["status"], "closed")
        self.assertEqual(polls[host_poll]["status"], "active")
        # 結束後還能對另一個投票投票
        room_service.cast_vote(
            self.database_path, room_id, host_poll,
            polls[host_poll]["options"][0]["id"], bob["id"], "reject")

        # 指定並列勝出：發起人可以、其他成員不行
        room_service.set_tie_winner(self.database_path, room_id, alice_poll, alice["id"], 2)
        with self.assertRaises(room_service.RoomError):
            room_service.set_tie_winner(self.database_path, room_id, alice_poll, bob["id"], 1)

        # 房主可以終止成員發起的投票
        third = room_service.create_poll(
            self.database_path, room_id, bob["id"], "宵夜", "", "", [5])
        room_service.close_poll(self.database_path, room_id, third, host["id"])
        self.assertEqual(self._polls_by_id(room_id, bob)[third]["status"], "closed")

        # 🔔 通知：結束的句子帶投票標題，分得出是哪一個
        items, _ = room_service.get_notifications(self.database_path, bob["id"])
        closed = [item for item in items if item["type"] == "poll_closed"]
        self.assertEqual({item["poll_id"] for item in closed}, {alice_poll, third})
        self.assertIn("多投票房 的投票 午餐 已結束", [item["message"] for item in closed])

    def test_members_can_add_options_to_active_poll(self):
        host = self._create_user("hostFive", "房主五")
        alice = self._create_user("aliceFive", "成員丙")
        outsider = self._create_user("outFive", "路人五")
        room_id = room_service.create_room(self.database_path, host["id"], "加選項房")
        self._join_room(room_id, host, alice)
        poll_id = room_service.create_poll(
            self.database_path, room_id, host["id"], "午餐", "", "", [1, 2])
        first_option = self._polls_by_id(room_id, host)[poll_id]["options"][0]["id"]
        room_service.cast_vote(self.database_path, room_id, poll_id, first_option, alice["id"], "approve")

        # 成員可以加；已經在投票裡的店（2）會略過
        added = room_service.add_poll_options(
            self.database_path, room_id, poll_id, alice["id"], [2, 3, "3", "亂填"])
        self.assertEqual(added, 1)
        options = self._polls_by_id(room_id, host)[poll_id]["options"]
        self.assertEqual([o["store_id"] for o in options], [1, 2, 3])
        self.assertEqual([o["added_by_name"] for o in options], [None, None, "成員丙"])
        self.assertEqual((options[0]["approve"], options[2]["approve"]), (1, 0))   # 原本的票不變，新的從 0 開始

        # 不能加的情況
        with self.assertRaises(room_service.RoomError):   # 全部都重複
            room_service.add_poll_options(self.database_path, room_id, poll_id, alice["id"], [1, 3])
        with self.assertRaises(room_service.RoomError):   # 什麼都沒選
            room_service.add_poll_options(self.database_path, room_id, poll_id, alice["id"], [])
        with self.assertRaises(room_service.RoomError):   # 不是成員
            room_service.add_poll_options(self.database_path, room_id, poll_id, outsider["id"], [4])
        with self.assertRaises(room_service.RoomError):   # 超過 10 間（已有 3 間，再加 8 間）
            room_service.add_poll_options(
                self.database_path, room_id, poll_id, alice["id"], list(range(4, 12)))
        room_service.add_poll_options(   # 剛好加到 10 間可以
            self.database_path, room_id, poll_id, alice["id"], list(range(4, 11)))
        self.assertEqual(len(self._polls_by_id(room_id, host)[poll_id]["options"]), 10)

        # 滿 10 間時房間頁不顯示「新增選項」；沒滿的投票有
        other = room_service.create_poll(
            self.database_path, room_id, alice["id"], "晚餐", "", "", [1])
        client = self._client()
        self._login(client, alice)
        page = client.get(f"/rooms/{room_id}").get_data(as_text=True)
        self.assertNotIn(f"/poll/{poll_id}/options", page)
        self.assertIn(f"/poll/{other}/options", page)
        self.assertIn("成員丙 新增", page)

        # 透過網頁路由新增：店家要是試算表裡有的，成功後回到那個投票
        with patch("app.load_restaurants") as fake_load:
            import pandas as pd
            fake_load.return_value = pd.DataFrame({"shop_id": [1, 2, 3]})
            response = client.post(f"/rooms/{room_id}/poll/{other}/options", data={
                "csrf_token": self._csrf(client, f"/rooms/{room_id}"), "store_id": ["2", "3"]})
            self.assertTrue(response.headers["Location"].endswith(f"#poll-{other}"))
            client.post(f"/rooms/{room_id}/poll/{other}/options", data={
                "csrf_token": self._csrf(client, f"/rooms/{room_id}"), "store_id": ["999"]})
        self.assertEqual([o["store_id"] for o in self._polls_by_id(room_id, alice)[other]["options"]], [1, 2, 3])

        # 投票結束後就不能加
        room_service.close_poll(self.database_path, room_id, other, alice["id"])
        with self.assertRaises(room_service.RoomError):
            room_service.add_poll_options(self.database_path, room_id, other, alice["id"], [4])

    def test_old_database_gets_creator_column(self):
        """舊資料庫（polls 沒有 created_by）：init_db 會加上欄位，舊投票的發起人填成房主，資料不會不見。"""
        old_path = os.path.join(self.temp_dir.name, "old.sqlite3")
        auth_service.init_db(old_path)
        host = auth_service.register_user(old_path, "oldHost", "舊房主", "safePass123")
        connection = sqlite3.connect(old_path)
        try:
            connection.executescript(
                """
                CREATE TABLE rooms (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                    host_id INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE polls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL,
                    title TEXT NOT NULL, meal_time TEXT, note TEXT,
                    status TEXT NOT NULL DEFAULT 'draft', winner_store_id INTEGER,
                    created_at TEXT NOT NULL DEFAULT '', closed_at TEXT
                );
                CREATE TABLE poll_options (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, poll_id INTEGER NOT NULL,
                    store_id INTEGER NOT NULL, UNIQUE (poll_id, store_id)
                );
                """
            )
            connection.execute("INSERT INTO rooms (id, name, host_id) VALUES (1, '舊房', ?)", (host["id"],))
            connection.execute("INSERT INTO polls (room_id, title, status) VALUES (1, '舊投票', 'active')")
            connection.execute("INSERT INTO poll_options (poll_id, store_id) VALUES (1, 7)")
            connection.commit()
        finally:
            connection.close()

        room_service.init_db(old_path)
        room_service.init_db(old_path)   # 重複執行也不會出錯
        connection = sqlite3.connect(old_path)
        try:
            row = connection.execute("SELECT title, created_by FROM polls").fetchone()
            option = connection.execute("SELECT store_id, added_by FROM poll_options").fetchone()
        finally:
            connection.close()
        self.assertEqual(row, ("舊投票", host["id"]))
        self.assertEqual(option, (7, None))   # 舊選項保留，added_by 留空（＝發起時就選好的）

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
