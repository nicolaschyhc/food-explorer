"""讀不到 Google 試算表時改用備份的測試（utils.load_restaurants）。不連網路。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import utils  # noqa: E402

HEADER = "shop_id,name,tags,price_min,price_max,area,building,address,hours,closed_days,note,lat,lon,place_id\n"
SHEET_CSV = (HEADER + "1,試算表的店,台式,100,200,清大校內,小吃部,,11:00-20:00,,,24.79,120.99,\n"
             "2,第二間,麵食,80,150,校外,,,,,,,,\n").encode("utf-8")
BACKUP_CSV = HEADER + "9,備份的店,台式,100,200,清大校內,小吃部,,11:00-20:00,,,24.79,120.99,\n"
# 試算表權限被改掉時，Google 回傳的是登入網頁
LOGIN_PAGE = b"<!DOCTYPE html><html><head><title>Sign in</title></head><body>Google</body></html>"


class LoadRestaurantsBackupTest(unittest.TestCase):
    def setUp(self):
        # 每個測試開始前清空快取，並用暫存的備份檔，不碰真的 data/restaurants_backup.csv
        utils._cache.update({"time": 0, "df": None, "source": None})
        self.tmp = tempfile.TemporaryDirectory()
        backup = Path(self.tmp.name) / "restaurants_backup.csv"
        backup.write_text(BACKUP_CSV, encoding="utf-8")
        patches = [
            patch.object(utils, "RESTAURANTS_BACKUP_CSV", backup),
            patch.object(utils.config, "spreadsheet_url",
                         return_value="https://docs.google.com/spreadsheets/d/abc/edit"),
            patch("builtins.print"),   # 不要讓警告訊息洗掉測試結果
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(utils._cache.update, {"time": 0, "df": None, "source": None})

    def test_reads_sheet_when_ok(self):
        with patch.object(utils, "download_sheet_csv", return_value=SHEET_CSV):
            df = utils.load_restaurants()
        self.assertEqual(utils.data_source(), "sheet")
        self.assertEqual(df["shop_id"].tolist(), [1, 2])

    def test_network_error_uses_backup(self):
        with patch.object(utils, "download_sheet_csv", side_effect=OSError("連不上")):
            df = utils.load_restaurants()
        self.assertEqual(utils.data_source(), "backup")
        self.assertEqual(df["name"].tolist(), ["備份的店"])

    def test_login_page_uses_backup(self):
        # 權限被改成不公開：Google 不報錯，回傳 HTML，要能認出來不是店家資料
        with patch.object(utils, "download_sheet_csv", return_value=LOGIN_PAGE):
            df = utils.load_restaurants()
        self.assertEqual(utils.data_source(), "backup")
        self.assertEqual(df["shop_id"].tolist(), [9])

    def test_empty_sheet_uses_backup(self):
        with patch.object(utils, "download_sheet_csv", return_value=HEADER.encode("utf-8")):
            utils.load_restaurants()
        self.assertEqual(utils.data_source(), "backup")

    def test_keeps_last_good_data_when_sheet_fails_later(self):
        with patch.object(utils, "download_sheet_csv", return_value=SHEET_CSV):
            utils.load_restaurants()
        utils._cache["time"] = 0   # 假裝 10 分鐘過去了，快取過期
        with patch.object(utils, "download_sheet_csv", side_effect=OSError("連不上")) as failing:
            df = utils.load_restaurants()
            self.assertEqual(df["shop_id"].tolist(), [1, 2])   # 還是上次試算表的資料，不是備份
            self.assertEqual(utils.data_source(), "sheet")
            utils.load_restaurants()                            # 10 分鐘內再讀：不會再去等 Google
            self.assertEqual(failing.call_count, 1)


class RealBackupFileTest(unittest.TestCase):
    def test_repo_backup_file_is_valid(self):
        """repo 裡的備份檔要讀得起來，而且是完整資料（不是 9 間的範例）。"""
        raw = utils.RESTAURANTS_BACKUP_CSV.read_bytes()
        df = utils.parse_restaurants_csv(raw)
        self.assertGreater(len(df), 100)


if __name__ == "__main__":
    unittest.main()
