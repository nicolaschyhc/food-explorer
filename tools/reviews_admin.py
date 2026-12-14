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
    python tools/reviews_admin.py reports-export 回報.csv
                                                  把還沒處理（pending）的回報匯出成 CSV

匯入可以重複執行：已經在資料庫裡的評論會自動略過，不會變成兩份。
"""
import sys
from pathlib import Path

# 新觀念：python 執行 tools/reviews_admin.py 時，只會在 tools/ 資料夾裡找 import 的檔案。
# 把上一層（專案根目錄）加進搜尋路徑，才 import 得到 review_store.py、config.py。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402（noqa：告訴檢查工具「import 不在檔案最上面是故意的」）

import config  # noqa: E402
import report_store  # noqa: E402
import review_store  # noqa: E402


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


COMMANDS = {
    "list": cmd_list, "delete": cmd_delete, "import-csv": cmd_import_csv,
    "import-sheet": cmd_import_sheet, "export": cmd_export, "backup": cmd_backup,
    "reports-backup": cmd_reports_backup, "reports-export": cmd_reports_export,
}

if __name__ == "__main__":
    # sys.argv：執行時打的字被拆成串列，例如 ["tools/reviews_admin.py", "delete", "7"]
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)   # 指令打錯或沒打 → 印出檔案最上面的用法說明
        raise SystemExit(1)
    COMMANDS[sys.argv[1]](sys.argv[2:])
