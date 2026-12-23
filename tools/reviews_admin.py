"""評論資料庫（data/reviews.db）的管理工具：搬舊資料、看評論、刪不當留言、備份、匯出。

以前評論存在 Google 試算表，可以直接在試算表上刪；改成 SQLite 後，改用這個工具管理。
真正做事的函式都在 review_store.py，這個檔案只負責「讀指令、印結果」。

用法（在專案根目錄，也就是 app.py 所在的資料夾執行）：
    python tools/reviews_admin.py list            看最新 20 則（含評論編號 id）
    python tools/reviews_admin.py list 50         看最新 50 則
    python tools/reviews_admin.py delete 7        刪除編號 7 的評論（會先顯示內容、問你確定嗎）
    python tools/reviews_admin.py import-csv data/reviews.csv
                                                  把 CSV 裡的舊評論搬進資料庫
    python tools/reviews_admin.py import-sheet    把舊的 Google 試算表 reviews 分頁搬進資料庫
                                                  （需要 secrets.toml 裡原本的服務帳戶設定、gspread 套件）
    python tools/reviews_admin.py export 評論.csv  匯出成 CSV（Excel 打得開）
    python tools/reviews_admin.py backup          備份資料庫到 data/backups/

回報資料庫（data/reports.db，使用者回報系統）也在這裡管理：
    python tools/reviews_admin.py reports-backup  備份 reports.db 到 data/backups/
                                                  （整個檔案複製，人潮回報也包含在裡面）
    python tools/reviews_admin.py reports-export 回報.csv
                                                  把還沒處理（pending）的回報匯出成 CSV

人潮回報（data/reports.db 的 crowd_reports 資料表）：
    python tools/reviews_admin.py crowd-delete 12 "2026-12-22 11:00" "2026-12-22 13:00"
                                                  刪除店家 12 在這段時間（台北時間，含開始、不含結束）的人潮回報
                                                  （處理惡意灌資料；會先顯示筆數、問你確定嗎）
    python tools/reviews_admin.py crowd-demo 12 --local
                                                  ⚠️ 只在自己電腦用：對店家 12 插入 4 筆假的人潮回報（4 個假裝置）
    python tools/reviews_admin.py crowd-demo 12 --local 6 --level 3
                                                  插入 6 筆、全部是「擠」（level 1 = 空、2 = 普通、3 = 擠）
    python tools/reviews_admin.py crowd-history-demo 12 --local
                                                  ⚠️ 只在自己電腦用：對店家 12 產生過去 4 週、平日／週末各時段的假回報，
                                                  用來看店家頁的「熱門時段」統計圖
    python tools/reviews_admin.py crowd-clear-demo
                                                  刪除所有 demo 假資料（device_hash 是 demo- 開頭的，兩種 demo 指令的都會刪）
    注意：網站會把人潮標籤快取 1 分鐘，用這些指令改完資料後，最多等 1 分鐘重新整理才會看到變化。
          統計圖快取 10 分鐘：跑完 crowd-history-demo（或 crowd-clear-demo）後，重新啟動 python app.py 最快。

匯入可以重複執行：已經在資料庫裡的評論會自動略過，不會變成兩份。
"""
import sys
from pathlib import Path

# 新觀念：python 執行 tools/reviews_admin.py 時，只會在 tools/ 資料夾裡找 import 的檔案。
# 把上一層（專案根目錄）加進搜尋路徑，才 import 得到 review_store.py、config.py。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os  # noqa: E402
import random  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402

import pandas as pd  # noqa: E402（noqa：告訴檢查工具「import 不在檔案最上面是故意的」）

import config  # noqa: E402
import report_service  # noqa: E402
import report_store  # noqa: E402
import review_store  # noqa: E402
from time_utils import TAIPEI, WEEKDAY_CHARS, now_taipei, now_utc, utc_text  # noqa: E402
from utils import load_restaurants, split_closed_days  # noqa: E402


def show(df):
    """把評論表格印成好讀的樣子：一則一行。"""
    if df.empty:
        print("（沒有評論）")
        return
    for r in df.to_dict("records"):
        comment = str(r["comment"]).replace("\n", " ")
        short = comment[:40] + ("…" if len(comment) > 40 else "")
        print(f"[{r['id']}] 店家 {r['shop_id']}｜{'★' * int(r['score'])}｜{r['nickname']}｜{r['time']}｜{short}")


def read_all_or_stop():
    """讀全部評論；讀不到就印出原因並結束程式。"""
    df = review_store.load_reviews()
    if review_store.last_error():
        raise SystemExit(review_store.last_error())
    return df


def cmd_list(args):
    limit = int(args[0]) if args else 20
    df = read_all_or_stop()
    print(f"資料庫：{config.reviews_db_path()}，共 {len(df)} 則，顯示最新 {min(limit, len(df))} 則：")
    show(df.tail(limit).iloc[::-1])   # tail：最後幾筆（最新的）；iloc[::-1]：倒過來，最新的在最上面


def cmd_delete(args):
    if not args or not args[0].isdigit():
        raise SystemExit("請給評論編號，例如：python tools/reviews_admin.py delete 7")
    review_id = int(args[0])
    df = read_all_or_stop()
    target = df[df["id"] == review_id]
    if target.empty:
        raise SystemExit(f"找不到編號 {review_id} 的評論（先用 list 查編號）")
    show(target)
    if input("確定要刪除這則評論嗎？刪除後無法復原（y/N）：").strip().lower() != "y":
        print("已取消")
        return
    print("已刪除" if review_store.delete_review(review_id) else "刪除失敗：找不到這則評論")


def report_import(added, skipped):
    print(f"新增 {added} 則，略過 {len(skipped)} 則")
    for line, reason in skipped:
        print(f"  第 {line} 列：{reason}")


def cmd_import_csv(args):
    if not args:
        raise SystemExit("請給 CSV 路徑，例如：python tools/reviews_admin.py import-csv data/reviews.csv")
    # dtype=str：全部先當文字讀進來，由 review_store 統一檢查、轉型
    df = pd.read_csv(args[0], encoding="utf-8-sig", dtype=str)
    report_import(*review_store.import_reviews(df))   # *：把 (新增數, 略過清單) 拆成兩個參數


def cmd_import_sheet(args):
    credentials, url = config.service_account(), config.reviews_sheet_url()
    if not credentials or not url:
        raise SystemExit("找不到服務帳戶或評論試算表網址（secrets.toml 的 [gcp_service_account]、[reviews_sheet]）")
    try:
        import gspread
    except ImportError:
        raise SystemExit("需要 gspread 套件：python -m pip install gspread")
    rows = gspread.service_account_from_dict(credentials).open_by_url(url).worksheet("reviews").get_all_values()
    if not rows:
        raise SystemExit("reviews 分頁是空的")
    df = pd.DataFrame(rows[1:], columns=rows[0])   # 第 1 列是標題，其他列是資料
    report_import(*review_store.import_reviews(df))


def cmd_export(args):
    if not args:
        raise SystemExit("請給輸出檔名，例如：python tools/reviews_admin.py export 評論.csv")
    print(f"已匯出 {review_store.export_csv(args[0])} 則到 {args[0]}")


def cmd_backup(args):
    print("已備份到", review_store.backup())


def cmd_reports_backup(args):
    print("回報資料庫已備份到", report_store.backup())


def cmd_reports_export(args):
    if not args:
        raise SystemExit("請給輸出檔名，例如：python tools/reviews_admin.py reports-export 回報.csv")
    print(f"已匯出 {report_store.export_pending_csv(args[0])} 筆待處理回報到 {args[0]}")


# ------------------------------------------------------------------
# 人潮回報
# ------------------------------------------------------------------
DEMO_PREFIX = "demo-"            # demo 假資料的 device_hash 開頭，crowd-clear-demo 靠它一次清掉
TIME_INPUT_FORMAT = "%Y-%m-%d %H:%M"


def taipei_input_to_utc_text(text):
    """把管理員打的台北時間（"2026-12-22 11:00"）轉成資料庫用的 UTC 文字；格式不對就結束程式。"""
    try:
        dt = datetime.strptime(text, TIME_INPUT_FORMAT).replace(tzinfo=TAIPEI)
    except ValueError:
        raise SystemExit(f"時間格式要像 \"2026-12-22 11:00\"（台北時間），你打的是：{text}")
    return utc_text(dt)


def cmd_crowd_delete(args):
    if len(args) != 3 or not args[0].isdigit():
        raise SystemExit('用法：python tools/reviews_admin.py crowd-delete 店家代號 "開始時間" "結束時間"\n'
                         '例如：python tools/reviews_admin.py crowd-delete 12 "2026-12-22 11:00" "2026-12-22 13:00"')
    shop_id = int(args[0])
    start, end = taipei_input_to_utc_text(args[1]), taipei_input_to_utc_text(args[2])
    if start >= end:
        raise SystemExit("開始時間要比結束時間早")
    count = report_store.count_crowd_between(shop_id, start, end)
    if count == 0:
        print("這段時間沒有這間店的人潮回報")
        return
    print(f"店家 {shop_id} 在 {args[1]} ～ {args[2]}（台北時間）共有 {count} 筆人潮回報")
    if input("確定要全部刪除嗎？建議先跑 reports-backup 備份。刪除後無法復原（y/N）：").strip().lower() != "y":
        print("已取消")
        return
    print(f"已刪除 {report_store.delete_crowd_between(shop_id, start, end)} 筆")


def running_on_server():
    """看起來是不是在 PythonAnywhere 上執行（它會設定這些環境變數）。"""
    return any(os.environ.get(name) for name in ("PYTHONANYWHERE_DOMAIN", "PYTHONANYWHERE_SITE"))


def cmd_crowd_demo(args):
    """插入假的人潮回報，練習 demo 用。只能在自己電腦用：正式站的標籤會被假資料影響。"""
    usage = "用法：python tools/reviews_admin.py crowd-demo 店家代號 --local [筆數] [--level 1~3]"
    if "--local" not in args:
        raise SystemExit("這個指令會插入假資料，只能在自己電腦上用。確定是本機的話，加上 --local。\n" + usage)
    if running_on_server():
        raise SystemExit("偵測到正在 PythonAnywhere 上執行，正式站不能插入假資料。")
    args = [a for a in args if a != "--local"]
    level = None
    if "--level" in args:
        i = args.index("--level")
        if i + 1 >= len(args) or args[i + 1] not in ("1", "2", "3"):
            raise SystemExit("--level 後面要接 1、2 或 3")
        level = int(args[i + 1])
        del args[i:i + 2]
    if not args or not args[0].isdigit():
        raise SystemExit(usage)
    shop_id = int(args[0])
    count = int(args[1]) if len(args) > 1 and args[1].isdigit() else 4
    count = max(1, min(count, 20))

    # 每筆用不同的假裝置，時間分散在最近 2～40 分鐘（都在 45 分鐘內，標籤算得到），大約一半有填排隊分鐘
    now = now_utc()
    tag = now.strftime("%H%M%S")   # 每次執行的假裝置名稱不一樣，重複執行也算不同人
    for n in range(count):
        minutes_ago = random.randint(2, 40)
        report_store.add_crowd(
            shop_id, level or random.randint(1, 3), f"{DEMO_PREFIX}{tag}-{n + 1}",
            wait_minutes=random.choice([None, 5, 10, 15, 20]),
            created_at=utc_text(now - timedelta(minutes=minutes_ago)),
        )
    print(f"已對店家 {shop_id} 插入 {count} 筆假的人潮回報。打開 /shop/{shop_id}，最多等 1 分鐘重新整理就會看到標籤。")
    print("練習完記得清掉：python tools/reviews_admin.py crowd-clear-demo")


# crowd-history-demo 的假人潮：{小時: level}，沒列出的小時是 1（空）。
# 平日午餐、晚餐兩個尖峰；週末比較晚起、晚餐最擠，demo 時切換分頁能看出差別
HISTORY_PATTERN = {
    "weekday": {11: 2, 12: 3, 13: 2, 17: 2, 18: 3, 19: 2},
    "weekend": {12: 2, 13: 2, 18: 3, 19: 3, 20: 2},
}
HISTORY_CHANCE = 0.7               # 每天每個營業小時，有多少機率產生一筆回報
HISTORY_DEFAULT_HOURS = [11, 12, 13, 17, 18, 19]   # 試算表沒填營業時間時，假裝這幾個小時有營業


def cmd_crowd_history_demo(args):
    """產生過去 4 週的假人潮回報，讓店家頁的「熱門時段」統計圖有東西可以畫。只能在自己電腦用。"""
    usage = "用法：python tools/reviews_admin.py crowd-history-demo 店家代號 --local"
    if "--local" not in args:
        raise SystemExit("這個指令會插入假資料，只能在自己電腦上用。確定是本機的話，加上 --local。\n" + usage)
    if running_on_server():
        raise SystemExit("偵測到正在 PythonAnywhere 上執行，正式站不能插入假資料。")
    args = [a for a in args if a != "--local"]
    if not args or not args[0].isdigit():
        raise SystemExit(usage)
    shop_id = int(args[0])
    df = load_restaurants()
    rows = df[df["shop_id"] == shop_id]
    if rows.empty:
        raise SystemExit(f"找不到店家 {shop_id}")
    shop = rows.iloc[0]
    closed = split_closed_days(shop.get("closed_days"))

    tag = now_utc().strftime("%H%M%S")   # 每次執行的假裝置名稱不一樣
    today = now_taipei().replace(hour=0, minute=0, second=0, microsecond=0)
    count = 0
    # 只產生「昨天以前」的資料：今天的即時標籤（最近 45 分鐘）不會被這些假資料影響
    for days_ago in range(1, report_service.CROWD_STATS_DAYS):
        day = today - timedelta(days=days_ago)
        if WEEKDAY_CHARS[day.weekday()] in closed:
            continue   # 公休日不會有人回報
        tab = "weekend" if day.weekday() >= 5 else "weekday"
        hours = report_service.chart_hours(shop, tab == "weekend") or HISTORY_DEFAULT_HOURS
        # 每個分頁的最後一個營業小時故意幾乎不產生資料 → 統計圖上會看到淺灰色的「回報不足」
        sparse_hour = hours[-1]
        for hour in hours:
            chance = 0.05 if hour == sparse_hour else HISTORY_CHANCE
            if random.random() >= chance:
                continue
            base = HISTORY_PATTERN[tab].get(hour, 1)
            # 大部分照固定模式，偶爾差一級，比較像真的資料（max/min 讓 level 留在 1～3）
            level = base if random.random() < 0.75 else max(1, min(3, base + random.choice([-1, 1])))
            when = day.replace(hour=hour, minute=random.randint(0, 59))   # 台北時間
            report_store.add_crowd(shop_id, level, f"{DEMO_PREFIX}hist{tag}-{count + 1}",
                                   created_at=utc_text(when))
            count += 1
    print(f"已對店家 {shop_id}（{shop['name']}）插入 {count} 筆過去 4 週的假人潮回報。")
    print(f"重新啟動 python app.py 後打開 /shop/{shop_id}，就會看到「熱門時段」統計圖。")
    print("練習完記得清掉：python tools/reviews_admin.py crowd-clear-demo")


def cmd_crowd_clear_demo(args):
    print(f"已刪除 {report_store.delete_crowd_by_prefix(DEMO_PREFIX)} 筆 demo 假資料")


COMMANDS = {
    "list": cmd_list, "delete": cmd_delete, "import-csv": cmd_import_csv,
    "import-sheet": cmd_import_sheet, "export": cmd_export, "backup": cmd_backup,
    "reports-backup": cmd_reports_backup, "reports-export": cmd_reports_export,
    "crowd-delete": cmd_crowd_delete, "crowd-demo": cmd_crowd_demo, "crowd-clear-demo": cmd_crowd_clear_demo,
    "crowd-history-demo": cmd_crowd_history_demo,
}

if __name__ == "__main__":
    # sys.argv：執行時打的字被拆成串列，例如 ["tools/reviews_admin.py", "delete", "7"]
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)   # 指令打錯或沒打 → 印出檔案最上面的用法說明
        raise SystemExit(1)
    COMMANDS[sys.argv[1]](sys.argv[2:])
