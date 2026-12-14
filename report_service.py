"""回報系統的邏輯層：驗證、防機器人、限頻、裝置代碼雜湊、後台要顯示的資料。
跟 review_service.py 一樣不放畫面程式（沒有 HTML、沒有 Flask 的 request），可以直接用 Python 測試。
資料怎麼存交給 report_store.py。

送出一筆回報的流程（三種回報都一樣）：
    looks_like_bot()   → honeypot 或填太快：默默拒收（假裝成功，其實不存）
    驗證欄位            → 不通過：回傳錯誤訊息，讓使用者修改
    check_limits()      → 每小時 5 筆、同店同欄位 24 小時 1 筆：回傳友善說明
    report_store.add_report() 存起來
"""
import hashlib
import hmac
import time
from datetime import timedelta

import pandas as pd

import config
import report_store
from time_utils import now_utc, taipei_text, utc_text
from utils import format_closed_days, format_hours, location_text, price_text, split_tags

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
        return (f"你這一小時已經送出 {HOURLY_LIMIT} 筆回報了，謝謝你這麼熱心！"
                "為了避免洗版，請過一陣子再送。")
    if shop_id is not None and field:
        since = utc_text(now_utc() - timedelta(hours=SAME_FIELD_HOURS))
        if report_store.exists_since(dev_hash, user_id, shop_id, field, since):
            return (f"你在 {SAME_FIELD_HOURS} 小時內已經回報過這間店的「{field}」了，"
                    "我們會一起處理，不用再送一次。")
    return None


# ------------------------------------------------------------------
# 欄位驗證的小工具
# ------------------------------------------------------------------
def _text(form, name):
    return str(form.get(name, "") or "").strip()


def _length_error(label, value, min_len, max_len):
    if not min_len <= len(value) <= max_len:
        if min_len <= 1:
            return f"{label}必填，且不超過 {max_len} 字"
        return f"{label}需要 {min_len}～{max_len} 字（目前 {len(value)} 字）"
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
        return False, "目前無法儲存回報，請稍後再試"
    return True, "已收到你的回報，謝謝！組員確認後會更新資料。"


SILENT_OK = (True, "已收到你的回報，謝謝！組員確認後會更新資料。")   # 機器人看到的「假成功」


# ------------------------------------------------------------------
# 三種回報
# ------------------------------------------------------------------
def submit_bug(form, ctx):
    """錯誤回報。回傳 (是否成功, 訊息)。"""
    if looks_like_bot(form):
        return SILENT_OK
    bug_type, description, contact = _text(form, "bug_type"), _text(form, "description"), _text(form, "contact")
    if bug_type not in BUG_TYPES:
        return False, "請選擇問題類型"
    error = (_length_error("問題描述", description, *LEN_BUG)
             or _length_error("聯絡方式", contact, 0, LEN_CONTACT))
    if error:
        return False, error
    return _save("bug", description, ctx, field=bug_type, contact=contact)


def submit_shop_fix(shop_id, form, ctx):
    """店家資料回報。shop_id 要先由 app.py 確認是存在的店。"""
    if looks_like_bot(form):
        return SILENT_OK
    field, suggestion, contact = _text(form, "field"), _text(form, "suggestion"), _text(form, "contact")
    if field not in SHOP_FIELDS:
        return False, "請選擇哪裡不對"
    error = (_length_error("建議內容", suggestion, *LEN_SUGGESTION)
             or _length_error("聯絡方式", contact, 0, LEN_CONTACT))
    if error:
        return False, error
    return _save("shop_fix", suggestion, ctx, shop_id=int(shop_id), field=field, contact=contact)


def submit_new_shop(form, ctx):
    """建議新增店家：四個欄位合併成一段文字存進 suggestion（資料表沒有專門的欄位）。"""
    if looks_like_bot(form):
        return SILENT_OK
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
