"""回報系統的邏輯層：驗證、防機器人、限頻、裝置代碼雜湊、後台要顯示的資料。
跟 review_service.py 一樣不放畫面程式（沒有 HTML、沒有 Flask 的 request），可以直接用 Python 測試。
資料怎麼存交給 report_store.py。

送出一筆回報的流程（三種回報都一樣）：
    looks_like_bot()   → honeypot 或填太快：默默拒收（假裝成功，其實不存）
    驗證欄位            → 不通過：回傳錯誤訊息，讓使用者修改
    check_limits()      → 每小時 5 筆、同店同欄位 24 小時 1 筆：回傳友善說明
    report_store.add_report() 存起來

人潮回報（階段 2）另外一套流程，在檔案下半部：
    submit_crowd()       → 驗證 level → 店家有營業嗎 → 限頻 → 存起來
    submit_crowd_wait()  → 送出後補填排隊分鐘數
    crowd_summary()      → 用最近 45 分鐘的回報算出「人少／普通／人多」標籤（純計算，可以直接測試）
    crowd_labels()       → 一次幫很多間店算標籤，結果快取 1 分鐘

時段統計圖（階段 3，/shop/<id> 的「熱門時段」）：
    crowd_hourly_grid()  → 把回報依「平日／週末 × 小時」分格，算每格筆數和中位數（純計算）
    crowd_hourly_stats() → 查一間店最近 28 天的回報、算好分格，結果快取 10 分鐘
    crowd_chart()        → 照營業時間排出每一條長條、標出「現在」，給模板畫圖（純計算）
"""
import hashlib
import hmac
import statistics
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

import config
import i18n
import report_store
from i18n import t   # 多國語言：給使用者看的人潮、回報文字用 t() 翻譯（不在網頁請求裡時回傳中文）
from time_utils import (WEEKDAY_CHARS, UTC_TEXT_FORMAT, now_utc, taipei_text, taipei_time_info, to_taipei,
                        utc_text)
from utils import (format_closed_days, format_hours, is_open_now, location_text, price_text, split_closed_days,
                   split_hours, split_tags)

# ============ 可以調整的規則 ============
SHOP_FIELDS = ["營業時間", "已歇業", "價位", "地址或位置", "標籤", "其他"]   # 店家資料回報：哪裡不對
BUG_TYPES = ["畫面跑版", "功能壞掉", "資料問題", "其他"]                    # 錯誤回報的類型
HOURLY_LIMIT = 5             # 同一裝置（或帳號）每小時最多幾筆回報
SAME_FIELD_HOURS = 24        # 同一裝置對同一間店同一欄位，幾小時內只能一筆
MULTI_REPORT_DEVICES = 3     # 幾個不同裝置回報同一間店同一欄位，就標成「多人回報」
MIN_FILL_SECONDS = 3         # 打開表單到送出最少要幾秒（太快的通常是機器人）
HONEYPOT_FIELD = "website"   # 隱藏欄位的名稱：真人看不到所以不會填，機器人常常每格都填
# 文字長度限制：(最少, 最多) 字
LEN_BUG = (10, 500)
LEN_SUGGESTION = (2, 300)
LEN_CONTACT = 100
LEN_SHOP_NAME = (1, 50)
LEN_SHOP_PLACE = (1, 100)
LEN_SHOP_CATEGORY = 30
LEN_SHOP_NOTE = 300
LEN_PAGE_URL = 300
LEN_USER_AGENT = 300
CLOSED_TODAY_TEXT = "評論時勾選「今天沒營業」"   # 評論表單自動產生的回報內容
# 後台顯示用的中文名稱（資料庫裡存英文代號）
KIND_LABELS = {"shop_fix": "店家資料", "new_shop": "建議新店", "bug": "錯誤回報"}
STATUS_LABELS = {"pending": "待處理", "accepted": "已採用", "rejected": "不採用", "duplicate": "重複"}

# ---- 人潮回報（階段 2）----
CROWD_LEVELS = {1: "空", 2: "普通", 3: "擠"}   # 按鈕上的字；資料庫存數字
CROWD_SAME_SHOP_MINUTES = 20   # 同一裝置對同一間店，幾分鐘內只能回報一筆
CROWD_HOURLY_LIMIT = 10        # 同一裝置（或帳號）每小時最多幾筆人潮回報
CROWD_WAIT_MAX = 120           # 排隊分鐘數最多填多少
CROWD_WAIT_EDIT_MINUTES = 20   # 送出後幾分鐘內還能補填排隊分鐘數
# 即時標籤
CROWD_WINDOW_MINUTES = 45      # 只看最近幾分鐘的回報
CROWD_HALF_LIFE_MINUTES = 15   # 半衰期：每過幾分鐘，一筆回報的權重就變成一半
CROWD_MIN_DEVICES = 2          # 至少幾個不同裝置回報才顯示標籤
CROWD_MIN_WAIT_REPORTS = 2     # 至少幾筆有填排隊分鐘數，才顯示「排隊約 X 分鐘」
CROWD_LOW_BELOW = 1.67         # 加權平均 < 這個值 → 人少
CROWD_HIGH_ABOVE = 2.33        # 加權平均 > 這個值 → 人多（中間是普通）
CROWD_CACHE_SECONDS = 60       # 標籤算好後快取幾秒
CROWD_NO_DATA_TEXT = "尚無即時回報"
# 時段統計圖（階段 3）
CROWD_STATS_DAYS = 28            # 看最近幾天的回報（28 天 = 4 週，平日、週末的天數都固定）
CROWD_STATS_MIN_REPORTS = 3      # 一格（例如「平日 12 點」）至少幾筆回報才畫出高度，不足的畫成淺灰
CROWD_STATS_CACHE_SECONDS = 600  # 統計結果每間店快取幾秒（10 分鐘；歷史統計不需要即時）
# =======================================


# ------------------------------------------------------------------
# 裝置代碼：只存「加鹽雜湊」後的值
# ------------------------------------------------------------------
def device_hash(device_id):
    """把 session 裡的隨機裝置代碼變成存資料庫用的雜湊值。

    新觀念：雜湊（hash）是「單向」的轉換：同樣的輸入一定得到同樣的輸出（所以能判斷是不是同一台裝置），
    但沒辦法從輸出倒推回輸入。HMAC 是「加了鹽（秘密）的雜湊」，鹽在 .env 的 REPORT_HASH_SALT。"""
    salt = config.report_hash_salt().encode("utf-8")
    return hmac.new(salt, str(device_id).encode("utf-8"), hashlib.sha256).hexdigest()


# ------------------------------------------------------------------
# 防機器人：honeypot + 最短填表時間
# ------------------------------------------------------------------
def _sign(text):
    """用 SECRET_KEY 幫一段文字做簽章，別人不知道密鑰就做不出正確的簽章。"""
    return hmac.new(config.secret_key().encode("utf-8"), text.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def make_form_token(now=None):
    """表單打開時放進隱藏欄位的值：「開始時間.簽章」。送出時用 looks_like_bot() 檢查。
    加簽章是為了不讓人隨手把開始時間改早，假裝填了很久。"""
    started = str(int(now if now is not None else time.time()))
    return f"{started}.{_sign(started)}"


def looks_like_bot(form, now=None):
    """honeypot 有填、時間戳記不對、或填表不到 MIN_FILL_SECONDS 秒 → True（像機器人）。
    form 是一個 dict（app.py 傳 request.form 進來）。"""
    if str(form.get(HONEYPOT_FIELD, "")).strip():
        return True
    started, _, signature = str(form.get("form_token", "")).partition(".")
    if not started.isdigit() or not hmac.compare_digest(_sign(started), signature):
        return True
    now = now if now is not None else time.time()
    return now - int(started) < MIN_FILL_SECONDS


# ------------------------------------------------------------------
# 限頻
# ------------------------------------------------------------------
def check_limits(dev_hash, user_id, shop_id=None, field=None):
    """沒超過限制回傳 None；超過了回傳要給使用者看的說明。
    限頻直接查資料庫（不是存在記憶體），所以伺服器重開也不會歸零。"""
    hour_ago = utc_text(now_utc() - timedelta(hours=1))
    if report_store.count_since(dev_hash, user_id, hour_ago) >= HOURLY_LIMIT:
        return t("你這一小時已經送出 {n} 筆回報了，謝謝你這麼熱心！為了避免洗版，請過一陣子再送。",
                 n=HOURLY_LIMIT)
    if shop_id is not None and field:
        since = utc_text(now_utc() - timedelta(hours=SAME_FIELD_HOURS))
        if report_store.exists_since(dev_hash, user_id, shop_id, field, since):
            # field 是資料庫存的中文（例如「營業時間」），顯示前才翻
            return t("你在 {n} 小時內已經回報過這間店的「{field}」了，我們會一起處理，不用再送一次。",
                     n=SAME_FIELD_HOURS, field=t(field))
    return None


# ------------------------------------------------------------------
# 欄位驗證的小工具
# ------------------------------------------------------------------
def _text(form, name):
    return str(form.get(name, "") or "").strip()


def _length_error(label, value, min_len, max_len):
    """字數不對時回傳說明；label 是欄位名稱（中文），組句子前先翻成使用者的語言。"""
    if not min_len <= len(value) <= max_len:
        if min_len == 0:   # 選填欄位（例如聯絡方式）：只會是太長，不能說「必填」
            return t("{label}不能超過 {max} 字", label=t(label), max=max_len)
        if min_len == 1:
            return t("{label}必填，且不超過 {max} 字", label=t(label), max=max_len)
        return t("{label}需要 {min}～{max} 字（目前 {n} 字）",
                 label=t(label), min=min_len, max=max_len, n=len(value))
    return None


def clean_page_url(value):
    """來源頁網址只收站內路徑（"/" 開頭），其他（外部網址、"//" 開頭）一律不存。"""
    value = str(value or "").strip()[:LEN_PAGE_URL]
    return value if value.startswith("/") and not value.startswith("//") else None


def _save(kind, suggestion, ctx, shop_id=None, field=None, contact=None):
    """三種回報共用：檢查限頻 → 存檔。回傳 (是否成功, 訊息)。
    ctx 是 app.py 整理好的 {"device_id", "user_id", "page_url", "user_agent"}。"""
    dev_hash = device_hash(ctx["device_id"])
    limited = check_limits(dev_hash, ctx.get("user_id"), shop_id, field)
    if limited:
        return False, limited
    try:
        report_store.add_report(
            kind, suggestion, dev_hash, shop_id=shop_id, field=field, contact=contact or None,
            page_url=clean_page_url(ctx.get("page_url")),
            user_agent=(str(ctx.get("user_agent") or "")[:LEN_USER_AGENT] or None),
            user_id=ctx.get("user_id"),
        )
    except Exception:
        return False, t("目前無法儲存回報，請稍後再試")
    return True, t(THANKS_TEXT)


THANKS_TEXT = "已收到你的回報，謝謝！組員確認後會更新資料。"


def _silent_ok():
    """機器人看到的「假成功」：跟真的成功顯示一樣的句子，讓機器人分不出來。
    寫成函式（不是固定的常數），每次呼叫才翻譯，才會是這次請求的語言。"""
    return True, t(THANKS_TEXT)


# ------------------------------------------------------------------
# 三種回報
# ------------------------------------------------------------------
def submit_bug(form, ctx):
    """錯誤回報。回傳 (是否成功, 訊息)。"""
    if looks_like_bot(form):
        return _silent_ok()
    bug_type, description, contact = _text(form, "bug_type"), _text(form, "description"), _text(form, "contact")
    if bug_type not in BUG_TYPES:
        return False, t("請選擇問題類型")
    error = (_length_error("問題描述", description, *LEN_BUG)
             or _length_error("聯絡方式", contact, 0, LEN_CONTACT))
    if error:
        return False, error
    return _save("bug", description, ctx, field=bug_type, contact=contact)


def submit_shop_fix(shop_id, form, ctx):
    """店家資料回報。shop_id 要先由 app.py 確認是存在的店。"""
    if looks_like_bot(form):
        return _silent_ok()
    field, suggestion, contact = _text(form, "field"), _text(form, "suggestion"), _text(form, "contact")
    if field not in SHOP_FIELDS:
        return False, t("請選擇哪裡不對")
    error = (_length_error("建議內容", suggestion, *LEN_SUGGESTION)
             or _length_error("聯絡方式", contact, 0, LEN_CONTACT))
    if error:
        return False, error
    return _save("shop_fix", suggestion, ctx, shop_id=int(shop_id), field=field, contact=contact)


def submit_new_shop(form, ctx):
    """建議新增店家：四個欄位合併成一段文字存進 suggestion（資料表沒有專門的欄位）。"""
    if looks_like_bot(form):
        return _silent_ok()
    name, place = _text(form, "shop_name"), _text(form, "place")
    category, note, contact = _text(form, "category"), _text(form, "note"), _text(form, "contact")
    error = (_length_error("店名", name, *LEN_SHOP_NAME)
             or _length_error("地點或地址", place, *LEN_SHOP_PLACE)
             or _length_error("類別", category, 0, LEN_SHOP_CATEGORY)
             or _length_error("備註", note, 0, LEN_SHOP_NOTE)
             or _length_error("聯絡方式", contact, 0, LEN_CONTACT))
    if error:
        return False, error
    suggestion = f"店名：{name}\n地點：{place}\n類別：{category or '（未填）'}\n備註：{note or '（未填）'}"
    return _save("new_shop", suggestion, ctx, contact=contact)


def report_closed_from_review(shop_id, ctx):
    """評論勾了「今天沒營業」：另外寫一筆 shop_fix（營業時間）回報。
    超過限頻或 24 小時內重複時就不寫，也不顯示錯誤（評論本身已經存好了）。回傳有沒有寫入。"""
    ok, _ = _save("shop_fix", CLOSED_TODAY_TEXT, ctx, shop_id=int(shop_id), field="營業時間")
    return ok


# ------------------------------------------------------------------
# 後台
# ------------------------------------------------------------------
def is_admin(user):
    """已登入，而且帳號在 .env 的 ADMIN_USERNAMES 裡。"""
    return bool(user) and str(user.get("username", "")).lower() in config.admin_usernames()


def current_value(shop, field):
    """試算表上這間店「目前」的值，讓組員跟使用者的建議對照。shop 是一列店家資料；沒有這間店回傳 None。"""
    if shop is None:
        return None
    if field == "營業時間":
        closed = format_closed_days(shop.get("closed_days"))
        return format_hours(shop.get("hours")) + (f"（公休：{closed}）" if closed else "")
    if field == "價位":
        return price_text(shop)
    if field == "地址或位置":
        return location_text(shop) or "未提供"
    if field == "標籤":
        return "、".join(split_tags(shop.get("tags"))) or "未提供"
    if field == "已歇業":
        return "試算表上仍列為營業中的店家"
    note = shop.get("note")
    return "備註：" + (str(note) if pd.notna(note) and str(note).strip() else "（無）")


def admin_reports(kind=None, status="pending", shops=None):
    """後台清單：回報 + 店名 + 試算表目前的值 + 是否多人回報，多人回報排最前面。
    shops 是店家資料表（DataFrame）；讀不到試算表時傳 None，店名和目前值就顯示不出來，但清單照常顯示。"""
    reports = report_store.list_reports(kind=kind, status=status)
    multi = report_store.multi_report_keys(MULTI_REPORT_DEVICES)
    by_id = {}
    if shops is not None and not shops.empty:
        by_id = {int(s["shop_id"]): s for _, s in shops.iterrows()}
    for r in reports:
        shop = by_id.get(r["shop_id"]) if r["shop_id"] is not None else None
        r["shop_name"] = str(shop["name"]) if shop is not None else None
        r["current"] = current_value(shop, r["field"]) if r["kind"] == "shop_fix" else None
        r["multi"] = r["kind"] == "shop_fix" and (r["shop_id"], r["field"]) in multi
        r["created_text"] = taipei_text(r["created_at"])
        r["handled_text"] = taipei_text(r["handled_at"])
    # sorted 是「穩定排序」：多人回報排前面，同一組裡維持原本「新的在前」的順序
    return sorted(reports, key=lambda r: not r["multi"])


def update_report(report_id, status, note):
    """後台改狀態。回傳 (是否成功, 訊息)。"""
    if status not in report_store.STATUSES:
        return False, "狀態不正確"
    note = str(note or "").strip()[:300] or None
    if not report_store.update_status(report_id, status, note):
        return False, "找不到這筆回報"
    return True, f"第 {report_id} 筆已更新"



# ------------------------------------------------------------------
# 人潮回報（階段 2）
#   不用審核、允許匿名；不收座標（位置不離開手機），所以也不做「到店才能回報」的檢查
# ------------------------------------------------------------------
def _parse_int(value):
    """把表單送來的文字轉成「0 以上的整數」，轉不了回傳 None。
    只接受純數字（"5" 可以；"5.5"、"-1"、"abc" 都不行）。"""
    text = str(value if value is not None else "").strip()
    return int(text) if text.isdigit() else None


def parse_level(value):
    """level 只接受 1、2、3，其他回傳 None。"""
    level = _parse_int(value)
    return level if level in CROWD_LEVELS else None


def parse_wait(value):
    """排隊分鐘數：空白 → (True, None)；0～120 的整數 → (True, 數字)；其他 → (False, None)。
    回傳兩個值，是因為「沒填」和「填錯」要分開處理：沒填可以，填錯要提醒。"""
    if value is None or str(value).strip() == "":
        return True, None
    minutes = _parse_int(value)
    if minutes is None or minutes > CROWD_WAIT_MAX:
        return False, None
    return True, minutes


def _parse_utc(text):
    """把資料庫的 UTC 文字（"2026-12-14T11:20:00Z"）變回帶時區的時間；格式不對回傳 None。"""
    try:
        return datetime.strptime(str(text), UTC_TEXT_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def check_crowd_limits(dev_hash, user_id, shop_id, now=None):
    """人潮回報的限頻。沒超過回傳 None；超過回傳要給使用者看的說明。"""
    now = now or now_utc()
    since = utc_text(now - timedelta(minutes=CROWD_SAME_SHOP_MINUTES))
    if report_store.crowd_exists_since(dev_hash, user_id, shop_id, since):
        return t("你在 {n} 分鐘內已經回報過這間店的人潮了，過一陣子再來更新吧！", n=CROWD_SAME_SHOP_MINUTES)
    hour_ago = utc_text(now - timedelta(hours=1))
    if report_store.crowd_count_since(dev_hash, user_id, hour_ago) >= CROWD_HOURLY_LIMIT:
        return t("你這一小時已經送出 {n} 筆人潮回報了，謝謝你這麼熱心！為了避免洗版，請過一陣子再送。",
                 n=CROWD_HOURLY_LIMIT)
    return None


def submit_crowd(shop, form, ctx, now=None):
    """送出一筆人潮回報。回傳 (是否成功, 訊息, 新回報的編號)；失敗時編號是 None。

    shop：這間店的資料（pandas 的一列），app.py 要先確認店家存在；營業判斷要用它的 hours、closed_days。
    form：{"level": "1"～"3", "wait_minutes": 選填}；ctx：app.py 的 report_context()。
    now：測試時可以傳一個固定的時間進來；不給 = 現在。"""
    now = now or now_utc()
    level = parse_level(form.get("level"))
    if level is None:
        return False, t("請選擇「空」、「普通」或「擠」"), None
    ok, wait = parse_wait(form.get("wait_minutes"))
    if not ok:
        return False, t("排隊分鐘數請填 0～{n} 的整數", n=CROWD_WAIT_MAX), None

    # 營業判斷：is_open_now 回傳 False 才拒收；None（試算表沒填營業時間、無法判斷）照收
    if not config.crowd_skip_open_check() and is_open_now(shop, now) is False:
        return False, t("這間店目前沒營業"), None

    shop_id = int(shop["shop_id"])
    dev_hash = device_hash(ctx["device_id"])
    limited = check_crowd_limits(dev_hash, ctx.get("user_id"), shop_id, now)
    if limited:
        return False, limited, None
    try:
        report_id = report_store.add_crowd(shop_id, level, dev_hash, user_id=ctx.get("user_id"),
                                           wait_minutes=wait, created_at=utc_text(now))
    except Exception:
        return False, t("目前無法儲存回報，請稍後再試"), None
    clear_crowd_cache(shop_id)   # 這間店有新回報了，下次重新計算（不用等快取過期）
    return True, t("感謝回報！"), report_id


def submit_crowd_wait(report_id, form, ctx, now=None):
    """送出人潮回報之後，補填「排隊大約幾分鐘」。回傳 (是否成功, 訊息)。
    只有「同一個裝置、送出不到 CROWD_WAIT_EDIT_MINUTES 分鐘、還沒填過」的回報可以補填。"""
    now = now or now_utc()
    text = str(form.get("wait_minutes") or "").strip()
    ok, wait = parse_wait(text)
    if not text or not ok:
        return False, t("排隊分鐘數請填 0～{n} 的整數", n=CROWD_WAIT_MAX)

    report = report_store.get_crowd(report_id)
    # 不是你的回報時，也回答「找不到」：不讓人知道別人的回報編號存不存在
    if report is None or report["device_hash"] != device_hash(ctx["device_id"]):
        return False, t("找不到這筆回報")
    created = _parse_utc(report["created_at"])
    if created is None or now - created > timedelta(minutes=CROWD_WAIT_EDIT_MINUTES):
        return False, t("送出超過 {n} 分鐘的回報不能再補填", n=CROWD_WAIT_EDIT_MINUTES)
    if report["wait_minutes"] is not None or not report_store.set_crowd_wait(report_id, wait):
        return False, t("這筆回報已經填過排隊時間了")
    clear_crowd_cache(report["shop_id"])
    return True, t("感謝回報！")


def crowd_summary(reports, now=None):
    """用一間店的人潮回報，算出即時人潮標籤。之後的時段統計、推薦也可以重用這個函式。

    reports：list of dict，每筆至少要有 level、wait_minutes、created_at（UTC 文字）、device_hash。
             可以直接傳 report_store.crowd_since() 的結果；超過 CROWD_WINDOW_MINUTES 分鐘的會自動略過。
    now：測試時可以傳固定的時間，例如「回報後 30 分鐘」，就能檢查權重有沒有變小。

    計算方式：
    1. 只看最近 45 分鐘的回報
    2. 每筆的權重 = 0.5 ^ (經過分鐘數 / 15)：剛送出 = 1，15 分鐘前 = 0.5，30 分鐘前 = 0.25
    3. 不同裝置少於 2 個 → 「尚無即時回報」
    4. 加權平均 = (每筆 level × 權重 的總和) ÷ (權重總和)
       < 1.67 人少、1.67～2.33 普通、> 2.33 人多
    5. 有填排隊分鐘數的回報 >= 2 筆 → 取中位數，顯示「排隊約 X 分鐘」

    回傳 dict：
      status：none／low／normal／high（給 CSS 上顏色用）
      text：要顯示的字（「人少」「普通」「人多」或「尚無即時回報」）
      average：加權平均（四捨五入到小數第 2 位），沒有標籤時是 None
      devices：幾個不同裝置回報（即使不到門檻也會算）
      wait_minutes：排隊分鐘數的中位數，不夠筆數時是 None
      latest_minutes：最近一筆是幾分鐘前（無條件捨去），沒有回報時是 None
      meta：「N 人回報 · 最近一筆 X 分鐘前」，沒有標籤時是 None
    """
    now = now or now_utc()
    recent = []   # [(經過分鐘數, 那筆回報), ...]
    for r in reports:
        created = _parse_utc(r.get("created_at"))
        if created is None:
            continue
        # max(..., 0)：伺服器時間些微誤差可能算出負的分鐘數，當作「剛剛」
        minutes = max((now - created).total_seconds() / 60, 0)
        if minutes <= CROWD_WINDOW_MINUTES:
            recent.append((minutes, r))

    devices = len({r["device_hash"] for _, r in recent})
    latest = int(min(m for m, _ in recent)) if recent else None
    result = {"status": "none", "text": CROWD_NO_DATA_TEXT, "average": None, "devices": devices,
              "wait_minutes": None, "latest_minutes": latest, "meta": None}
    if devices < CROWD_MIN_DEVICES:
        return result

    # 加權平均：越新的回報權重越大（** 是次方，0.5 ** 2 = 0.25）
    weights = [0.5 ** (m / CROWD_HALF_LIFE_MINUTES) for m, _ in recent]
    average = sum(w * int(r["level"]) for w, (_, r) in zip(weights, recent)) / sum(weights)
    if average < CROWD_LOW_BELOW:
        result.update(status="low", text="人少")
    elif average > CROWD_HIGH_ABOVE:
        result.update(status="high", text="人多")
    else:
        result.update(status="normal", text="普通")
    result["average"] = round(average, 2)

    # 排隊時間取「中位數」：排序後最中間的值，不會被一個亂填 120 分鐘的人拉得太高
    waits = [int(r["wait_minutes"]) for _, r in recent if r.get("wait_minutes") is not None]
    if len(waits) >= CROWD_MIN_WAIT_REPORTS:
        # int(x + 0.5)：一般的四捨五入（Python 的 round(7.5) 會變 8、round(6.5) 會變 6，容易搞混）
        result["wait_minutes"] = int(statistics.median(waits) + 0.5)

    # 這裡固定用中文（i18n.DEFAULT）：結果會被放進快取，大家共用，不能存某個人的語言。
    # 要顯示時，crowd_labels 會用 crowd_display 換成使用者的語言
    result["meta"] = _crowd_meta(devices, latest, i18n.DEFAULT)
    return result


def _crowd_meta(devices, latest, lang):
    """「N 人回報 · 最近一筆 X 分鐘前」，用 lang 語言組出來。"""
    when = (i18n.translate("不到 1 分鐘前", lang) if latest == 0
            else i18n.translate("{n} 分鐘前", lang, n=latest))
    return i18n.translate("{n} 人回報 · 最近一筆 {when}", lang, n=devices, when=when)


def crowd_display(summary):
    """把 crowd_summary 的結果（中文）換成使用者目前的語言，回傳一份新的 dict，不改到快取裡的那份。

    為什麼不在 crowd_summary 直接翻？因為結果會快取 1 分鐘、所有人共用；
    如果存的是英文，下一個用中文看的人就會看到英文。所以「快取存中文，拿出來要顯示時才翻」。
    """
    shown = dict(summary)
    shown["text"] = t(summary["text"])
    if summary.get("meta"):
        shown["meta"] = _crowd_meta(summary["devices"], summary["latest_minutes"], i18n.get_lang())
    return shown


# 快取：{shop_id: (算好的時間, 標籤 dict)}。存在記憶體裡，伺服器重開就清空（反正 1 分鐘就過期）。
# 注意：正式站如果開了好幾個程式（worker），每個程式有自己的快取；
#       某個程式收到新回報只會清掉自己的，其他程式最多晚 1 分鐘才更新。
_crowd_cache = {}


def clear_crowd_cache(shop_id=None):
    """清掉某間店的快取；不給 shop_id = 全部清掉（測試用）。"""
    if shop_id is None:
        _crowd_cache.clear()
    else:
        _crowd_cache.pop(int(shop_id), None)


def crowd_labels(shop_ids):
    """一次幫很多間店算即時人潮標籤，回傳 {shop_id: crowd_summary 的結果（已換成使用者的語言）}。

    做法：快取裡還沒過期的直接用；其他的店「合起來查一次資料庫」（report_store.crowd_since），
    再分組、各自算 crowd_summary。這樣 20 張卡片只要查 1 次，不是 20 次。"""
    ids = list(dict.fromkeys(int(i) for i in shop_ids))   # 去掉重複、保留順序
    clock = time.time()
    result, missing = {}, []
    for shop_id in ids:
        cached = _crowd_cache.get(shop_id)
        if cached and clock - cached[0] < CROWD_CACHE_SECONDS:
            result[shop_id] = cached[1]
        else:
            missing.append(shop_id)
    if missing:
        now = now_utc()
        since = utc_text(now - timedelta(minutes=CROWD_WINDOW_MINUTES))
        grouped = {shop_id: [] for shop_id in missing}
        for row in report_store.crowd_since(missing, since):
            grouped[row["shop_id"]].append(row)
        for shop_id in missing:
            summary = crowd_summary(grouped[shop_id], now)
            _crowd_cache[shop_id] = (clock, summary)
            result[shop_id] = summary
    # 快取裡是中文，回傳前才換成使用者的語言
    return {shop_id: crowd_display(summary) for shop_id, summary in result.items()}


# ------------------------------------------------------------------
# 時段統計圖（階段 3）
#   「平日中午通常很擠、下午兩點比較空」這種長期趨勢，跟上面的即時標籤分開算：
#   即時標籤只看最近 45 分鐘；統計圖看最近 28 天，而且不分新舊，每筆都一樣重要
# ------------------------------------------------------------------
TABS = (("weekday", "平日"), ("weekend", "週末"))   # 統計圖的兩個分頁：(代號, 顯示的字)


def crowd_hourly_grid(reports):
    """把一間店的回報依「平日／週末 × 小時（台北時間）」分格。純計算，可以直接測試。

    reports：list of dict，每筆至少要有 level、created_at（UTC 文字），跟 report_store.crowd_since() 回傳的一樣。
    回傳：{"weekday": {12: {"count": 5, "median": 2}, ...}, "weekend": {...}, "total": 全部筆數}
      - 小時用台北時間：資料庫存 UTC 的 04:00 = 台北 12:00
      - median（中位數）：把這格的 level 排好取最中間的；筆數是偶數時取中間兩個的平均（可能是 1.5、2.5）
        用中位數不用平均，是因為一兩個人亂按「擠」不會把整格拉高
    """
    levels = {"weekday": {}, "weekend": {}}   # 先收集每格的 level：{"weekday": {12: [2, 3, 2]}}
    total = 0
    for r in reports:
        created = _parse_utc(r.get("created_at"))
        if created is None:
            continue
        local = to_taipei(created)
        tab = "weekend" if local.weekday() >= 5 else "weekday"
        # setdefault：這一格還沒有清單就先放一個空的，再把 level 加進去
        levels[tab].setdefault(local.hour, []).append(int(r["level"]))
        total += 1
    grid = {tab: {hour: {"count": len(values), "median": statistics.median(values)}
                  for hour, values in cells.items()}
            for tab, cells in levels.items()}
    grid["total"] = total
    return grid


# 快取：{shop_id: (算好的時間, crowd_hourly_grid 的結果)}，跟上面的 _crowd_cache 同樣做法
_stats_cache = {}


def crowd_hourly_stats(shop_id, now=None):
    """一間店最近 CROWD_STATS_DAYS 天的分格統計，結果快取 CROWD_STATS_CACHE_SECONDS 秒。
    查資料庫直接重用 report_store.crowd_since（傳一間店進去就好），不另外寫 SQL。"""
    shop_id = int(shop_id)
    clock = time.time()
    cached = _stats_cache.get(shop_id)
    if cached and clock - cached[0] < CROWD_STATS_CACHE_SECONDS:
        return cached[1]
    since = utc_text((now or now_utc()) - timedelta(days=CROWD_STATS_DAYS))
    grid = crowd_hourly_grid(report_store.crowd_since([shop_id], since))
    _stats_cache[shop_id] = (clock, grid)
    return grid


def clear_stats_cache():
    """清掉全部統計快取（測試用）。"""
    _stats_cache.clear()


def _minutes_of_day(text):
    """ "11:30" → 690（從半夜 0 點算起的第幾分鐘）；格式不對會出錯（ValueError、IndexError）。"""
    hour, minute = text.split(":")
    return int(hour) * 60 + int(minute)


def chart_hours(shop, weekend):
    """這間店「平日」或「週末」營業的是哪幾個小時，照營業的先後排好，例如 [11, 12, 13, 17, 18, 19]。

    - 某個小時只要有營業到（例如 11:30 開門），那個小時就算進去
    - 跨午夜（例如 18:00-02:00）→ [18, 19, …, 23, 0, 1]
    - 那幾天全部公休（例如週六、日都休）→ []（模板會顯示「這段時間沒有營業」）
    - 試算表沒填營業時間 → None（呼叫的人改用「有回報的小時」）
    試算表的營業時間每天都一樣，只有公休日不同，所以平日、週末用的是同一組時段。"""
    days = WEEKDAY_CHARS[5:] if weekend else WEEKDAY_CHARS[:5]   # "六日" 或 "一二三四五"
    closed = split_closed_days(shop.get("closed_days"))
    if all(day in closed for day in days):
        return []
    hours = []
    for start, end in split_hours(shop.get("hours")):
        try:
            s, e = _minutes_of_day(start), _minutes_of_day(end)
        except (ValueError, IndexError):
            continue   # 這一段打錯字，跳過
        first, last = s // 60, -(-e // 60)   # -(-e // 60)：除以 60 後「無條件進位」，14:30 → 15（14 點那條要算）
        if s < e:
            span = list(range(first, last))
        elif s > e:   # 跨午夜
            span = list(range(first, 24)) + list(range(0, last))
        else:
            continue
        hours += [h for h in span if h not in hours]
    return hours or None


def _level_text(median):
    """中位數換成文字，門檻跟即時標籤一樣（CROWD_LOW_BELOW、CROWD_HIGH_ABOVE），不另外訂一套。"""
    if median < CROWD_LOW_BELOW:
        return t("人少")
    if median > CROWD_HIGH_ABOVE:
        return t("人多")
    return t("普通")


def crowd_chart(shop, grid, now=None):
    """把 crowd_hourly_stats 的結果整理成模板畫圖要的資料。純計算。

    「現在」每次都重新判斷，不放進快取，所以統計快取 10 分鐘也不會標錯小時。
    回傳 dict：
      enough：整張圖至少有一格達到 CROWD_STATS_MIN_REPORTS 筆（False → 模板改顯示「資料還不夠」）
      total：最近 28 天的回報筆數；weeks：幾週（給「根據最近 4 週 N 筆回報」用）
      min_reports：每格至少幾筆（說明文字用）
      default_tab：今天是平日還是週末，一打開就顯示那一頁
      tabs：[{"key", "label", "bars": [...]}, ...]，每條長條是
            {"hour", "count", "enough", "percent": 高度 %（不足時是 None）, "text", "now", "aria"}
    """
    info = taipei_time_info(now)
    today_tab = "weekend" if info["is_weekend"] else "weekday"
    tabs, enough = [], False
    for key, label in TABS:
        cells = grid.get(key, {})
        hours = chart_hours(shop, key == "weekend")
        if hours is None:            # 沒填營業時間：畫「有回報的那幾個小時」
            hours = sorted(cells)
        bars = []
        for hour in hours:
            cell = cells.get(hour, {"count": 0, "median": None})
            ok = cell["count"] >= CROWD_STATS_MIN_REPORTS
            enough = enough or ok
            text = _level_text(cell["median"]) if ok else t("回報不足")
            is_now = key == today_tab and hour == info["hour"]
            bars.append({
                "hour": hour, "count": cell["count"], "enough": ok,
                # 高度 = 中位數 ÷ 3（level 最大是 3）：空 → 33%、普通 → 67%、擠 → 100%
                "percent": round(cell["median"] / max(CROWD_LEVELS) * 100) if ok else None,
                "text": text, "now": is_now,
                # 螢幕閱讀器念的說明；「現在」那一格多一句
                "aria": (t("{hour} 點：{text}（{n} 筆），現在", hour=hour, text=text, n=cell["count"]) if is_now
                         else t("{hour} 點：{text}（{n} 筆）", hour=hour, text=text, n=cell["count"])),
            })
        # 統計圖每次都重新組（快取的是 crowd_hourly_stats 的數字），所以這裡可以直接翻
        tabs.append({"key": key, "label": t(label), "bars": bars})
    return {"enough": enough, "total": grid.get("total", 0), "weeks": CROWD_STATS_DAYS // 7,
            "min_reports": CROWD_STATS_MIN_REPORTS,
            "default_tab": today_tab, "tabs": tabs}
