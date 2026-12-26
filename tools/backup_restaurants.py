"""把 Google 試算表的店家資料下載下來，存成備份檔 data/restaurants_backup.csv。

為什麼要備份：網站平常讀 Google 試算表。萬一讀不到（試算表被刪、共用權限被改、Google 暫時擋下），
utils.load_restaurants() 會改讀這個備份檔，網站才不會整個壞掉。

什麼時候執行：每次改完試算表（新增、刪除、修改店家）之後跑一次，再把備份檔 commit。
備份不會自己更新，忘記跑的話，出事時網站會顯示舊的店家資料。

用法（在專案根目錄，也就是 app.py 所在的資料夾執行）：
    python tools/backup_restaurants.py           下載並覆蓋備份檔
    python tools/backup_restaurants.py --force   店家數量比舊備份少很多時，確認沒問題後用這個強制覆蓋

需要的設定（跟網站一樣，放在 .env 或 .streamlit/secrets.toml）：
    SPREADSHEET_URL    店家資料的 Google 試算表
"""
import sys
from pathlib import Path

# 新觀念：python 執行 tools/ 裡的檔案時，只會在 tools/ 資料夾裡找 import 的檔案。
# 把上一層（專案根目錄）加進搜尋路徑，才 import 得到 config.py、utils.py。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

import config  # noqa: E402
import utils  # noqa: E402

# 新的店家數量少於舊備份的這個比例，就先停下來（避免把「被誤刪一大半的試算表」存成備份）
MIN_KEEP_RATIO = 0.8


def count_shops(df):
    """算有幾間店（shop_id 不是空白的列數）。"""
    return int(df["shop_id"].notna().sum())


def main(argv):
    force = "--force" in argv
    url = config.spreadsheet_url()
    if not url:
        raise SystemExit("找不到試算表網址：請在 .env 或 .streamlit/secrets.toml 設定 SPREADSHEET_URL")

    print("下載 Google 試算表中……")
    raw = utils.download_sheet_csv(url)
    new_count = count_shops(utils.parse_restaurants_csv(raw))   # 內容不對會在這裡丟出錯誤，不會覆蓋備份

    backup = utils.RESTAURANTS_BACKUP_CSV
    if backup.exists():
        old_count = count_shops(pd.read_csv(backup, encoding="utf-8-sig"))
        print(f"舊備份：{old_count} 間店 → 試算表現在：{new_count} 間店")
        if new_count < old_count * MIN_KEEP_RATIO and not force:
            raise SystemExit(
                "店家數量少了很多，先不覆蓋備份。請確認試算表沒有被誤刪；"
                "確定沒問題的話，加上 --force 再執行一次。"
            )
    else:
        print(f"試算表現在：{new_count} 間店（第一次建立備份）")

    # 直接存 Google 給的原始內容，不經過 pandas 轉換（避免數字格式、時間文字被改掉）
    backup.write_bytes(raw)
    print(f"已存到 {backup.relative_to(utils.DATA_DIR.parent)}")
    print("記得把這個檔案 commit，伺服器 git pull 之後才會有最新的備份。")


if __name__ == "__main__":
    main(sys.argv[1:])
