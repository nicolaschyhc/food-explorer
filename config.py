"""讀取設定與金鑰（取代 Streamlit 的 st.secrets）。

找設定的順序：
1. 環境變數（.env 檔，部署平台的設定頁也是用這個）
2. .streamlit/secrets.toml（跟 Streamlit 版共用同一份，不用重複填）

這兩個檔案都有金鑰，絕對不要 commit 到 GitHub。
"""
import json
import os
from pathlib import Path

from dotenv import load_dotenv

try:
    import tomllib            # Python 3.11 以上內建
except ModuleNotFoundError:   # Python 3.10 以下要另外安裝 tomli（requirements.txt 已寫好）
    import tomli as tomllib

BASE_DIR = Path(__file__).parent
SECRETS_TOML = BASE_DIR / ".streamlit" / "secrets.toml"

load_dotenv(BASE_DIR / ".env")  # 把 .env 裡的設定載入成環境變數


def _secrets_toml():
    """讀 secrets.toml；檔案不存在就回傳空字典。"""
    if not SECRETS_TOML.exists():
        return {}
    with open(SECRETS_TOML, "rb") as f:
        return tomllib.load(f)


def get(env_name, *toml_path):
    """先找環境變數 env_name，找不到再照 toml_path 去 secrets.toml 裡找。

    例：get("SPREADSHEET_URL", "connections", "gsheets", "spreadsheet")
        → 先看 .env 的 SPREADSHEET_URL，沒有就讀 secrets.toml 的 [connections.gsheets] spreadsheet
    """
    value = os.environ.get(env_name)
    if value:
        return value
    node = _secrets_toml()
    for key in toml_path:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node or None


# ---------- 各功能用到的設定 ----------
def spreadsheet_url():
    """店家資料的 Google 試算表網址。"""
    return get("SPREADSHEET_URL", "connections", "gsheets", "spreadsheet")


def places_api_key():
    """Google Places API 金鑰。"""
    return get("GOOGLE_PLACES_API_KEY", "GOOGLE_PLACES_API_KEY")


def reviews_sheet_url():
    """舊的評論 Google 試算表網址。
    評論已改存 SQLite，現在只有 tools/reviews_admin.py 的「import-sheet」（把舊評論搬進資料庫）會用到。"""
    return get("REVIEWS_SHEET_URL", "reviews_sheet", "spreadsheet")


def reviews_db_path():
    """評論 SQLite 資料庫檔案的位置（Path 物件）。

    預設是專案裡的 data/reviews.db；想放別的地方，就在 .env 設 REVIEWS_DB_PATH=路徑。
    （例如跑測試時指到暫存資料夾，才不會弄髒真正的評論）
    相對路徑一律從專案資料夾算起，不管你是在哪個資料夾執行 python。
    """
    path = Path(os.environ.get("REVIEWS_DB_PATH") or "data/reviews.db")
    return path if path.is_absolute() else BASE_DIR / path


def service_account():
    """Google 服務帳戶金鑰（字典）；沒設定回傳 None。

    .env 裡可以用 GCP_SERVICE_ACCOUNT_FILE=金鑰.json 的路徑；
    沒設定就讀 secrets.toml 的 [gcp_service_account]。
    """
    path = os.environ.get("GCP_SERVICE_ACCOUNT_FILE")
    if path:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    info = _secrets_toml().get("gcp_service_account")
    return dict(info) if info else None


def secret_key():
    """Flask 用來保護 session 的密鑰。部署時一定要在 .env 設 SECRET_KEY。"""
    # 用 or 而不是 get 的預設值：.env 裡寫了「SECRET_KEY=」但沒填時，讀到的是空字串 ""，
    # get 的預設值不會生效，Flask 會因為沒有密鑰而每頁都出錯；用 or 才會把空字串也當成「沒設定」。
    return os.environ.get("SECRET_KEY") or "dev-only-change-me"


def auth_database_path():
    """使用者資料庫路徑；部署時可用 AUTH_DATABASE_PATH 指定持久化磁碟。"""
    path = os.environ.get("AUTH_DATABASE_PATH", "").strip()
    return Path(path) if path else BASE_DIR / "data" / "users.sqlite3"


def session_cookie_secure():
    """HTTPS 部署時設 SESSION_COOKIE_SECURE=true。"""
    return os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes", "on")


# ---------- 使用者回報系統 ----------
def reports_db_path():
    """回報 SQLite 資料庫的位置（Path 物件），預設 data/reports.db；跟評論的 reviews.db 分開。
    跑測試時可以設 REPORTS_DB_PATH 指到暫存資料夾。"""
    path = Path(os.environ.get("REPORTS_DB_PATH") or "data/reports.db")
    return path if path.is_absolute() else BASE_DIR / path


def admin_usernames():
    """可以進後台 /admin/reports 的帳號（.env 的 ADMIN_USERNAMES，逗號分隔）。
    回傳小寫的 set；帳號資料表比對時不分大小寫，這裡也一樣。沒設定 = 沒有人是管理員。"""
    raw = os.environ.get("ADMIN_USERNAMES", "")
    return {name.strip().lower() for name in raw.split(",") if name.strip()}


def report_hash_salt():
    """把裝置代碼做雜湊時加的「鹽」（.env 的 REPORT_HASH_SALT）。部署時一定要設一串亂碼。

    新觀念：鹽（salt）是一段只有伺服器知道的秘密文字。雜湊前先混進去，
    就算資料庫外流，別人也沒辦法用「猜代碼 → 算雜湊 → 比對」的方式反推出原本的裝置代碼。"""
    return os.environ.get("REPORT_HASH_SALT", "dev-only-report-salt")


def crowd_skip_open_check():
    """本機測試用：.env 設 CROWD_SKIP_OPEN_CHECK=1 時，人潮回報不檢查店家有沒有營業。
    方便在半夜或公休日測試回報功能。正式站不要設！"""
    return os.environ.get("CROWD_SKIP_OPEN_CHECK", "").strip().lower() in ("1", "true", "yes", "on")


# ---------- 推播通知（Web Push） ----------
# 三個值都放在 .env，用 python tools/make_vapid_keys.py 產生金鑰。
# 沒設定 VAPID_PUBLIC_KEY、VAPID_PRIVATE_KEY 時，推播功能整個關閉（個人資料頁不顯示開關），網站照常運作。
def vapid_public_key():
    """公鑰：會放進網頁給瀏覽器用，公開沒關係。"""
    return os.environ.get("VAPID_PUBLIC_KEY", "").strip()


def vapid_private_key():
    """私鑰：只有伺服器能知道，絕對不要 commit 或印出來。"""
    return os.environ.get("VAPID_PRIVATE_KEY", "").strip()


def vapid_subject():
    """聯絡方式（mailto:信箱 或 https 網址）：推播服務有問題時用來聯絡我們。"""
    return os.environ.get("VAPID_SUBJECT", "").strip() or "mailto:admin@example.com"
