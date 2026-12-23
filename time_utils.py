"""時間工具：全站「現在幾點」都從這裡拿，不要在別的檔案直接寫 datetime.now()。

為什麼需要這個檔案？
- 正式站（PythonAnywhere）的伺服器時區是 UTC，比台灣慢 8 小時。
  如果寫 datetime.now()（不指定時區），拿到的是「伺服器所在地」的時間，
  台灣中午 12 點時，伺服器會以為是早上 4 點，「營業中」就會判斷錯。
- 所以規則是：
  - 存進資料庫 → 用 now_utc()（UTC 是全世界共通的標準時間，不會因為伺服器搬家而改變）
  - 顯示給使用者、判斷營業時段 → 用 now_taipei() 或 to_taipei()

新觀念：zoneinfo 是 Python 3.9 之後內建的時區模組，ZoneInfo("Asia/Taipei") 就是台北時區。
Linux（PythonAnywhere）系統本身就有時區資料；Windows 沒有，要靠 requirements.txt 裡的 tzdata 套件。

注意：評論（reviews.db）因為舊資料都是台北時間，維持存台北時間；之後的回報（reports.db）才開始存 UTC。
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
WEEKDAY_CHARS = "一二三四五六日"   # 對應 weekday()：週一 = 0 … 週日 = 6


def now_utc():
    """現在的 UTC 時間（帶時區資訊），存資料庫用。"""
    return datetime.now(timezone.utc)


def to_taipei(dt):
    """把時間轉成台北時間。

    - 帶時區的時間（例如 now_utc() 的結果）：換算成台北時間。
    - 不帶時區的時間（naive，例如 datetime(2026, 12, 14, 5, 0)）：當作 UTC，
      因為我們規定存進資料庫的都是 UTC。
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TAIPEI)


def now_taipei():
    """現在的台北時間（帶時區資訊），顯示和判斷時段用。"""
    return datetime.now(TAIPEI)


def taipei_time_info(now=None):
    """回傳台北時間「現在幾點、星期幾、平日還是週末」。

    now 可以不給（= 現在）；測試時可以傳一個固定的時間進來，會先轉成台北時間。
    回傳範例：{"hour": 12, "minute": 30, "weekday": 5, "weekday_char": "六", "is_weekend": True}
    """
    now = to_taipei(now) if now else now_taipei()
    return {
        "hour": now.hour,
        "minute": now.minute,
        "weekday": now.weekday(),                 # 週一 = 0 … 週日 = 6
        "weekday_char": WEEKDAY_CHARS[now.weekday()],
        "is_weekend": now.weekday() >= 5,         # 5 = 週六、6 = 週日
    }


# ---------- 存進資料庫的文字格式（階段 1：回報系統開始使用） ----------
# SQLite 沒有專門的「時間」型態，所以存成文字。格式固定成 "2026-12-14T11:20:00Z"：
# - 結尾的 Z 代表 UTC（國際通用的寫法）
# - 格式固定、位數固定，所以「文字比大小」= 「時間比先後」，SQL 可以直接用 >= 篩選最近一小時
UTC_TEXT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_text(dt=None):
    """把時間轉成存資料庫用的 UTC 文字；不給 dt = 現在。"""
    dt = dt or now_utc()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime(UTC_TEXT_FORMAT)


def taipei_text(value, fmt="%Y-%m-%d %H:%M"):
    """把資料庫裡的 UTC 文字轉成台北時間的顯示文字；空值回傳空字串，格式不對就原樣回傳。"""
    if not value:
        return ""
    try:
        dt = datetime.strptime(str(value), UTC_TEXT_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return str(value)
    return to_taipei(dt).strftime(fmt)
