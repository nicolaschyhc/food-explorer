"""檢查「評論存到 Google 試算表」的設定，一步一步告訴你卡在哪。
不會印出金鑰，網址也只顯示前後幾個字。

用法（在專案根目錄）：
    python check_cloud.py          只檢查，不寫入
    python check_cloud.py --write  最後多做一次寫入測試（會新增一列再刪掉）
"""
import sys

import streamlit as st

WRITE = "--write" in sys.argv
HEADER = ["shop_id", "nickname", "score", "comment", "time"]


def stop(message):
    print(f"\n>>> 卡在這裡：{message}")
    raise SystemExit(1)


def mask(url):
    return url[:45] + " ... " + url[-8:] if len(url) > 60 else url


print("步驟 1：讀取 .streamlit/secrets.toml")
try:
    blocks = list(st.secrets.keys())
except Exception as error:
    stop(f"讀取 secrets 失敗：{error}")
print("  找到的區塊：", blocks)
if not blocks:
    stop("一個區塊都沒讀到。檔案是空的、沒存檔，或不在『目前資料夾\\.streamlit\\secrets.toml』。")
for name in ("gcp_service_account", "reviews_sheet"):
    print(f"  [{name}]：", "有" if name in blocks else "【缺少】")
if "gcp_service_account" not in blocks or "reviews_sheet" not in blocks:
    stop("缺少上面標示【缺少】的區塊。注意名稱要完全一樣（底線、小寫）。這就是評論悄悄存進本機 CSV 的原因。")

print("\n步驟 2：檢查服務帳戶欄位")
account = dict(st.secrets["gcp_service_account"])
print("  type =", repr(account.get("type")))
if account.get("type") != "service_account":
    stop('type 必須是 "service_account"。')
key = account.get("private_key", "")
print("  private_key 開頭正確：", key.startswith("-----BEGIN PRIVATE KEY-----"),
      "| 結尾正確：", key.strip().endswith("-----END PRIVATE KEY-----"),
      "| 內含換行數：", key.count("\n"))
if not key.startswith("-----BEGIN PRIVATE KEY-----"):
    stop("private_key 內容不完整，請用轉換指令重新產生。")
print("  client_email =", account.get("client_email"))
print("  ↑ 這個信箱必須就是你在試算表『共用』裡加入的那一個。")

url = st.secrets["reviews_sheet"].get("spreadsheet", "")
print("\n步驟 3：評論試算表網址 =", mask(url) if url else "【空的】")
if "docs.google.com/spreadsheets/d/" not in url:
    stop("網址看起來不是試算表網址，請從瀏覽器網址列重新複製。")

print("\n步驟 4：連線到 Google 並開啟 reviews 分頁")
try:
    import gspread
except ImportError:
    stop("找不到 gspread 套件。請執行：python -m pip install gspread")
try:
    client = gspread.service_account_from_dict(account)
    sheet = client.open_by_url(url)
    print("  已開啟試算表：", sheet.title)
    ws = sheet.worksheet("reviews")
except Exception as error:
    name = type(error).__name__
    hint = {
        "SpreadsheetNotFound": "試算表沒分享給上面的 client_email，或網址不對。請重做『共用』並給編輯者權限。",
        "WorksheetNotFound": "試算表裡沒有叫 reviews 的分頁（全小寫）。請把分頁改名。",
        "APIError": "多半是 Google Sheets API 或 Google Drive API 沒啟用，或沒有權限。",
        "RefreshError": "金鑰無效或已被刪除，請重新建立金鑰；也可能是電腦時間不準。",
    }.get(name, "請把下面這行錯誤貼給協助你的人（已不含金鑰）。")
    stop(f"{name}：{str(error)[:200]}\n    建議：{hint}")
print("  已找到 reviews 分頁")

print("\n步驟 5：檢查標題列")
values = ws.get_all_values()
header = values[0] if values else []
print("  第 1 列內容：", header)
if header[: len(HEADER)] != HEADER:
    stop(f"第 1 列（A1 到 E1）必須依序是：{', '.join(HEADER)}（全小寫英文）。")
print(f"  標題正確，目前有 {len(values) - 1} 筆評論")

if WRITE:
    print("\n步驟 6：寫入測試（新增一列再刪掉）")
    try:
        ws.append_row([0, "診斷測試", 5, "可以刪除", "2000-01-01 00:00"], value_input_option="RAW")
        ws.delete_rows(len(ws.get_all_values()))
    except Exception as error:
        stop(f"{type(error).__name__}：{str(error)[:200]}\n    建議：確認共用權限是『編輯者』，不是『檢視者』。")
    print("  寫入成功，測試列已刪除")

print("\n>>> 全部通過：雲端設定沒問題。")
print(">>> 如果網站的評論仍然沒進試算表，代表網站程式（review_service.py / review.py）還沒改成使用 review_store。")