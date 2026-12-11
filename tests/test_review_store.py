"""review_store.py（SQLite 評論儲存）的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_review_store -v

新觀念：unittest 是 Python 內建的測試工具。
每個 test_ 開頭的函式是一個測試；self.assertEqual(a, b) 代表「a 一定要等於 b，不然就算失敗」。
每個測試都用一個全新的暫存資料庫（setUp），測完就丟掉（tearDown），完全不會碰到真正的 data/reviews.db。
"""
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 讓 tests/ 裡 import 得到專案的檔案
import review_store  # noqa: E402


class ReviewStoreTest(unittest.TestCase):
    def setUp(self):
        """每個測試開始前：建一個暫存資料夾，讓 review_store 把資料庫開在那裡。"""
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REVIEWS_DB_PATH"] = str(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        """每個測試結束後：刪掉暫存資料夾，並把環境變數恢復原狀。"""
        del os.environ["REVIEWS_DB_PATH"]
        self.tmp.cleanup()

    def test_empty_database(self):
        df = review_store.load_reviews()
        self.assertTrue(df.empty)
        self.assertEqual(list(df.columns), ["id"] + review_store.REVIEW_COLUMNS)
        self.assertIsNone(review_store.last_error())

    def test_save_then_load_keeps_order_and_types(self):
        review_store.save_review(7, "小明", 5, "好吃")
        review_store.save_review(2, "小華", 3, "普通")
        df = review_store.load_reviews()
        self.assertEqual(df["nickname"].tolist(), ["小明", "小華"])   # 舊的在前
        self.assertEqual(df["shop_id"].tolist(), [7, 2])
        self.assertEqual(df["score"].dtype.kind, "i")                # i = 整數型態
        self.assertRegex(df["time"][0], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_sql_injection_is_stored_as_plain_text(self):
        evil = "'); DROP TABLE reviews;--"
        review_store.save_review(1, "壞人", 1, evil)
        self.assertEqual(review_store.load_reviews()["comment"].tolist(), [evil])

    def test_database_rejects_bad_score(self):
        with self.assertRaises(sqlite3.IntegrityError):
            review_store.save_review(1, "某人", 9, "分數超出範圍")
        self.assertTrue(review_store.load_reviews().empty)           # 失敗的那筆沒有寫進去

    def test_delete(self):
        review_store.save_review(1, "甲", 4, "留著")
        review_store.save_review(1, "乙", 1, "不當留言")
        bad_id = int(review_store.load_reviews()["id"].iloc[-1])
        self.assertTrue(review_store.delete_review(bad_id))
        self.assertFalse(review_store.delete_review(bad_id))         # 再刪一次：已經不存在
        self.assertEqual(review_store.load_reviews()["nickname"].tolist(), ["甲"])

    def test_import_skips_bad_rows_and_duplicates(self):
        df = pd.DataFrame({
            "shop_id": ["1", "1", "x", "2"],
            "nickname": ["匿名", "高維園", "某人", ""],
            "score": ["4", "4", "5", "3"],
            "comment": ["6767", "nthu", "壞資料", "沒暱稱"],
            "time": ["2026-11-17 13:36", "2026-11-17 14:38", "2026-11-18 10:00", "2026-11-18 11:00"],
        })
        added, skipped = review_store.import_reviews(df)
        self.assertEqual(added, 2)
        self.assertEqual([line for line, _ in skipped], [4, 5])     # 第 4、5 列不合格
        added_again, skipped_again = review_store.import_reviews(df)
        self.assertEqual(added_again, 0)                             # 重複執行不會變兩份
        self.assertEqual(len(review_store.load_reviews()), 2)

    def test_backup_and_export(self):
        review_store.save_review(3, "丙", 5, "備份我")
        backup_path = review_store.backup(Path(self.tmp.name) / "backups")
        conn = sqlite3.connect(backup_path)
        try:
            self.assertEqual(conn.execute("SELECT comment FROM reviews").fetchall(), [("備份我",)])
        finally:
            conn.close()   # Windows 上沒關閉的話，測試結束時暫存檔會刪不掉
        csv_path = Path(self.tmp.name) / "out.csv"
        self.assertEqual(review_store.export_csv(csv_path), 1)
        self.assertEqual(pd.read_csv(csv_path, encoding="utf-8-sig")["comment"].tolist(), ["備份我"])

    def test_many_people_writing_at_once(self):
        """10 個執行緒（模擬 10 個人）同時各送出 20 則，一則都不能少。"""
        def writer(n):
            for i in range(20):
                review_store.save_review(1, f"使用者{n}", 4, f"第 {i} 則")
        threads = [threading.Thread(target=writer, args=(n,)) for n in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()   # join：等這個執行緒做完
        self.assertEqual(len(review_store.load_reviews()), 200)

    def test_read_error_does_not_crash(self):
        """資料庫檔案壞掉時，load_reviews 回傳空表格並記下原因，而不是讓網頁當掉。"""
        Path(os.environ["REVIEWS_DB_PATH"]).write_text("這不是資料庫")
        review_store._state["ready_path"] = None
        df = review_store.load_reviews()
        self.assertTrue(df.empty)
        self.assertIn("暫時讀不到評論", review_store.last_error())


if __name__ == "__main__":
    unittest.main()
