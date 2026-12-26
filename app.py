"""Flask 主程式：決定「哪個網址 → 執行哪個函式 → 用哪個 HTML 模板顯示」。

本機執行：
    pip install -r requirements.txt
    python app.py
然後打開 http://127.0.0.1:5000
（設定會自動讀 .streamlit/secrets.toml，跟 Streamlit 版共用，不用另外填）

Streamlit 版已經全部搬完（舊程式在 main 分支和 git 歷史裡）：
    home.py             → home()        + templates/home.html
    app_pages/info.py   → info()        + templates/info.html
                        → shop_detail() + templates/shop.html（Google 即時資訊＋評論）
    app_pages/dice.py   → dice()        + templates/dice.html
    app_pages/review.py → review()      + templates/review.html
    ui.py 的樣式        → static/style.css、templates/base.html

12/03 新增加權推薦、12/10 合併進 main（伺服器的計算在 recommend.py）：
    店家資訊頁「✨ 幫我推薦」、骰子頁「🎡 轉盤」都用：
      /api/recommend        → 符合條件的店＋不需要位置的分數（JSON）
      /api/recommend/cards  → 指定幾間店的卡片 HTML
    距離、排名、抽籤都在瀏覽器（static/recommend.js、static/wheel.js），使用者位置不會傳給伺服器。
"""
import hmac
import mimetypes
import secrets
import sqlite3
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request, send_from_directory,
    session, url_for,
)

import auth_service
import chat_service
import config
import i18n
import push_service
import recommend
import report_service
import report_store
import review_store
import room_service
from places_api import get_place_details
from review_service import add_comment, comment_data
from utils import (
    all_tags, data_source, filter_by_tags, format_closed_days, format_hours,
    format_review_time, is_open_now, load_restaurants, location_label, location_text, map_link,
    map_points, note_text, price_text, shops_geojson, split_tags,
)

# 有些 Windows 電腦會把 .js 誤認成純文字，瀏覽器就拒絕註冊 service worker；這裡明確指定檔案類型
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".webmanifest")

app = Flask(__name__)
app.secret_key = config.secret_key()  # session（記住「你是誰」）需要一把密鑰
app.config.update(
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=config.session_cookie_secure(),
)
auth_service.init_db(config.auth_database_path())
report_store.init_db()   # 回報資料庫 data/reports.db：資料表不存在就自動建立
room_service.init_db(config.auth_database_path())
chat_service.init_db(config.auth_database_path())   # 好友對話（要在 users 資料表之後建立）
push_service.init_db(config.auth_database_path())   # 推播通知的訂閱資料（也要在 users 之後）

ASSET_DIR = Path(__file__).parent / "assets"   # 吉祥物、logo 等圖片（跟 Streamlit 版共用）

# ============ 店家資訊頁：可自行調整（跟 app_pages/info.py 一樣）============
ICONS = {
    "便當": "🍱", "南洋": "🍛", "台式": "🧋", "小吃": "🥟", "西式": "🍝",
    "鍋物": "🍲", "韓式": "🥘", "飯類": "🍚", "日式": "🍣", "早餐": "🥪",
    "素食": "🥗", "自助餐": "🍽️", "飲料甜點": "🍰", "麵類": "🍜",
    "速食": "🍟", "捲餅": "🌮", "飲料": "🥤", "甜點": "🧁", "咖啡": "☕",
    "炸物": "🍗", "燒烤": "🍢", "漢堡": "🍔", "披薩": "🍕", "宵夜": "🌙",
    "冰品": "🍧",
}
DEFAULT_ICON = "🍴"
FASTEST_SHOP = "一番快餐"
HOT_MIN_REVIEWS = 3      # Hot：至少幾則評論才列入
HOT_MAX_SHOPS = 8        # Hot：最多幾間
MARQUEE_SECONDS = 20     # 跑馬燈跑完一輪的秒數（越大越慢）
BUDGET_MAX = 300         # 預算滑桿最大值（= 不限制）
MAX_CARDS = 20           # 搜尋結果最多顯示幾張卡片
# 注意：「離我最近」只會排序頁面上已有的卡片（static/info.js），
#       店家超過 MAX_CARDS 間時要改成伺服器送出全部結果
# =============================================================================


# ------------------------------------------------------------------
# 每一頁都會用到的東西
# ------------------------------------------------------------------
@app.before_request
def give_session_key():
    """取代 st.session_state["session_key"]：每位使用者第一次來就發一個代號，防洗版靠它分辨是誰。"""
    if "session_key" not in session:
        session["session_key"] = uuid.uuid4().hex
    user_id = session.get("user_id")
    g.current_user = (
        auth_service.get_user_by_id(config.auth_database_path(), user_id) if user_id else None
    )
    if user_id and g.current_user is None:
        session.pop("user_id", None)
        session.permanent = False


def csrf_token():
    """表單用的隨機值，避免其他網站冒用使用者的登入狀態送出請求。"""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


def valid_csrf_token():
    expected = session.get("_csrf_token", "")
    submitted = request.form.get("csrf_token", "")
    # 先 encode 成位元組再比：compare_digest 直接比「含中文的字串」會出錯（網站變成 500 錯誤），
    # 有人亂送 csrf_token 時應該是「驗證失敗」，不是讓伺服器出錯
    return bool(expected and submitted
                and hmac.compare_digest(expected.encode("utf-8"), submitted.encode("utf-8")))


def is_auth_ajax():
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def auth_error(template, message, status=400):
    if is_auth_ajax():
        return jsonify(success=False, message=message), status
    flash(message)
    return render_template(template), status


def asset_url(filename):
    """assets/ 裡有這張圖就回傳網址，沒有回傳 None（模板就改顯示 emoji）。"""
    return f"/assets/{filename}" if (ASSET_DIR / filename).exists() else None


# 人潮回報的三顆按鈕（templates/_crowd.html）要用的 {1: "空", 2: "普通", 3: "擠"}。
# 為什麼不放進下面的 inject_globals？_crowd.html 是用 {% from ... import %} 載入的巨集，
# 這種寫法拿不到 inject_globals 給的變數，只拿得到 jinja_env.globals 裡的「全域變數」。
app.jinja_env.globals["crowd_levels"] = report_service.CROWD_LEVELS

# 多國語言：模板裡用 {{ _('找店家') }} 翻譯文字（i18n.py）。
# 跟 crowd_levels 一樣放進全域變數，用 {% from ... import %} 載入的巨集裡也能用 _()。
app.jinja_env.globals["_"] = i18n.t
# 也可以當「篩選器」用，翻譯一整個清單：{{ shop.tags | map("t") | join(_("、")) }}
#（類別標籤要給程式比對，資料裡維持中文，只在顯示時翻譯）
app.jinja_env.filters["t"] = i18n.t


@app.context_processor
def inject_globals():
    """讓每個模板都拿得到這些東西，不用每個函式各傳一次。"""
    return {
        "data_source": data_source(),
        "asset_url": asset_url,
        "current_user": g.current_user,
        "csrf_token": csrf_token,
        "is_admin": report_service.is_admin(g.current_user),   # 頁尾要不要顯示「後台」連結
        "lang": i18n.get_lang(),               # 目前語言代碼，給 <html lang> 和語言切換用
        "lang_names": i18n.LANG_NAMES,         # {"zh-Hant": "繁體中文", "en": "English"}
        "i18n_dict": i18n.js_dict(),           # 放進 window.I18N 給 JS 的 t() 用
    }


# ------------------------------------------------------------------
# 多國語言：切換語言
# ------------------------------------------------------------------
@app.route("/lang/<code>")
def set_language(code):
    """把選的語言存進 cookie，再導回原本的頁面（?next=/原本的網址）。

    用一般連結（GET）就好、不用表單和 CSRF：切換語言不會改到任何資料，沒登入也能用。
    """
    if code not in i18n.SUPPORTED:
        abort(404)
    response = redirect(i18n.safe_next_url(request.args.get("next"), url_for("home")))
    # max_age 是 cookie 的有效秒數：一年；samesite="Lax" 是瀏覽器建議的安全設定
    response.set_cookie(i18n.COOKIE_NAME, code, max_age=365 * 24 * 60 * 60, samesite="Lax")
    return response


# ------------------------------------------------------------------
# PWA：service worker 和離線頁面
# ------------------------------------------------------------------
@app.route("/sw.js")
def service_worker():
    """service worker 必須從網站「根目錄」提供，才能管到整個網站（/info、/dice…）。
    檔案本身放在 static/sw.js，這裡只是換個網址給它。"""
    response = send_from_directory(app.static_folder, "sw.js")
    response.headers["Cache-Control"] = "no-cache"   # 讓瀏覽器每次都檢查有沒有新版
    return response


@app.route("/offline")
def offline():
    return render_template("offline.html", label=None)


@app.route("/download")
def download():
    """下載頁：期末海報的 QR code 掃了會到這裡（網頁版、Android APK、iPhone 說明）。"""
    return render_template("download.html")


@app.route("/.well-known/assetlinks.json")
def assetlinks():
    """Android app（PWABuilder 打包的 APK）用來確認「這個網站和 app 是同一個團隊的」的驗證檔。
    Android 規定一定要放在網站的 /.well-known/assetlinks.json，檔案本身放在 static/assetlinks.json。
    檔案要等 PWABuilder 打包後才拿得到；還沒放進去時，send_from_directory 找不到檔案會自動回 404，
    網站其他頁面不受影響。mimetype：告訴瀏覽器這是 JSON（Content-Type: application/json）。"""
    return send_from_directory(app.static_folder, "assetlinks.json", mimetype="application/json")


@app.route("/assets/<path:filename>")
def assets(filename):
    return send_from_directory(ASSET_DIR, filename)


def shop_card(shop):
    """把一列 pandas 資料整理成模板好用的 dict。
    模板裡不適合寫太多 Python 邏輯，所以先在這裡算好。"""
    points = map_points(pd.DataFrame([shop]))   # 有座標 → [{name, lat, lon}]；沒有座標 → []
    return {
        "id": int(shop["shop_id"]),
        "name": shop["name"],
        "open": is_open_now(shop),                    # True / False / None
        "tags": split_tags(shop["tags"]),
        "price": price_text(shop),
        "location": location_label(shop),          # 畫面用：區域會翻譯
        "hours": format_hours(shop["hours"]),
        "closed": format_closed_days(shop["closed_days"]),
        "note": note_text(shop.get("note")),       # 備註：固定的幾句會翻譯，沒有備註是 None
        "map_url": map_link(shop["name"], location_text(shop)),   # Google 地圖搜尋要用中文地址
        "points": points,
        # 給 static/info.js 在瀏覽器裡算距離用（卡片的 data-lat、data-lng）；沒有座標就是 None
        "lat": points[0]["lat"] if points else None,
        "lng": points[0]["lon"] if points else None,
        "has_place_id": pd.notna(shop.get("place_id")) and bool(str(shop.get("place_id")).strip()),
    }


def attach_crowd(cards):
    """幫一批店家卡片加上即時人潮標籤（card["crowd"]），回傳同一個 list。
    report_service.crowd_labels 會「一次查詢」抓出這些店最近 45 分鐘的回報，不是每間店查一次。
    資料庫讀不到時，標籤就不顯示（card["crowd"] = None），頁面照常能用。"""
    try:
        labels = report_service.crowd_labels([c["id"] for c in cards])
    except Exception:
        app.logger.exception("讀取人潮標籤失敗")
        labels = {}
    for card in cards:
        card["crowd"] = labels.get(card["id"])
    return cards


def hot_shops(shops, reviews):
    """Hot：評論數 >= HOT_MIN_REVIEWS，先比平均分數、再比評論數，最多 HOT_MAX_SHOPS 間。
    沒有任何店符合時，退回顯示清單最前面的幾間店。（邏輯跟 Streamlit 版相同）"""
    fallback = [str(n) for n in shops["name"].head(min(3, HOT_MAX_SHOPS))]
    try:
        if reviews.empty or "score" not in reviews.columns:
            return fallback
        data = reviews.copy()
        data["score"] = pd.to_numeric(data["score"], errors="coerce")
        data = data.dropna(subset=["shop_id", "score"])
        stats = data.groupby("shop_id")["score"].agg(avg="mean", n="count").reset_index()
        stats = stats[stats["n"] >= HOT_MIN_REVIEWS]
        stats = stats.sort_values(["avg", "n"], ascending=[False, False])
        id_to_name = dict(zip(shops["shop_id"], shops["name"]))
        names = [str(id_to_name[i]) for i in stats["shop_id"] if i in id_to_name]
        return names[:HOT_MAX_SHOPS] or fallback
    except Exception:
        return fallback


# ------------------------------------------------------------------
# 首頁（對應 home.py）
# ------------------------------------------------------------------
@app.route("/")
def home():
    return render_template("home.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.current_user:
        return redirect(url_for("home"))
    if request.method == "POST":
        if not valid_csrf_token():
            return auth_error("register.html", i18n.t("表單已過期，請重新整理後再試。"))
        password = request.form.get("password", "")
        if password != request.form.get("confirm_password", ""):
            return auth_error("register.html", i18n.t("兩次輸入的密碼不一致。"))
        try:
            auth_service.register_user(
                config.auth_database_path(),
                request.form.get("username", ""),
                request.form.get("display_name", ""),
                password,
            )
        except auth_service.AuthValidationError as error:
            return auth_error("register.html", str(error))
        except auth_service.UsernameTakenError as error:
            return auth_error("register.html", str(error), 409)
        except sqlite3.Error:
            app.logger.exception("註冊時無法存取使用者資料庫")
            return auth_error("register.html", i18n.t("伺服器暫時無法處理註冊，請稍後再試。"), 500)
        if is_auth_ajax():
            return jsonify(success=True, message=i18n.t("註冊成功，請使用新帳號登入。"), redirect=url_for("login"))
        flash(i18n.t("註冊成功，請使用新帳號登入。"))
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user:
        return redirect(url_for("home"))
    if request.method == "POST":
        if not valid_csrf_token():
            return auth_error("login.html", i18n.t("表單已過期，請重新整理後再試。"))
        try:
            user = auth_service.authenticate_user(
                config.auth_database_path(),
                request.form.get("username", ""),
                request.form.get("password", ""),
            )
        except sqlite3.Error:
            app.logger.exception("登入時無法存取使用者資料庫")
            return auth_error("login.html", i18n.t("伺服器暫時無法處理登入，請稍後再試。"), 500)
        if user is None:
            return auth_error("login.html", i18n.t("帳號或密碼錯誤。"), 401)
        session.clear()
        session["user_id"] = user["id"]
        session.permanent = True
        if is_auth_ajax():
            return jsonify(success=True, message=i18n.t("登入成功。"), redirect=url_for("home"))
        flash(i18n.t("登入成功。"))
        return redirect(url_for("home"))
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    if not valid_csrf_token():
        flash(i18n.t("表單已過期，請重新整理後再試。"))
        return redirect(url_for("home"))
    session.clear()
    flash(i18n.t("已登出。"))
    return redirect(url_for("home"))


@app.route("/profile", methods=["GET", "POST"])
def profile():
    if not g.current_user:
        return redirect(url_for("login"))
    if request.method == "POST":
        if not valid_csrf_token():
            flash(i18n.t("表單已過期，請重新整理後再試。"))
            return redirect(url_for("profile"))
        action = request.form.get("action", "")
        try:
            if action == "display_name":
                g.current_user = auth_service.update_display_name(
                    config.auth_database_path(),
                    g.current_user["id"],
                    request.form.get("display_name", ""),
                )
                flash(i18n.t("顯示名稱已更新。"))
            elif action == "password":
                new_password = request.form.get("new_password", "")
                if new_password != request.form.get("confirm_password", ""):
                    raise auth_service.AuthValidationError("兩次輸入的新密碼不一致。")
                auth_service.update_password(
                    config.auth_database_path(),
                    g.current_user["id"],
                    request.form.get("current_password", ""),
                    new_password,
                )
                flash(i18n.t("密碼已更新。"))
            else:
                flash(i18n.t("無法辨識個人資料操作。"))
        except auth_service.AuthValidationError as error:
            flash(str(error))
        except sqlite3.Error:
            app.logger.exception("更新個人資料時無法存取使用者資料庫")
            flash(i18n.t("伺服器暫時無法更新個人資料，請稍後再試。"))
        return redirect(url_for("profile"))

    try:
        friends_list = auth_service.get_friends(
            config.auth_database_path(), g.current_user["id"]
        )
        friend_count = len(friends_list)
    except sqlite3.Error:
        app.logger.exception("讀取個人資料時無法存取好友資料")
        friend_count = 0

    response = app.make_response(render_template(
        "profile.html",
        friend_count=friend_count,
        # 推播通知的公鑰；沒設定時是空字串，頁面就不顯示「推播通知」開關
        vapid_public_key=config.vapid_public_key(),
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


# ------------------------------------------------------------------
# 房間投票
# ------------------------------------------------------------------
def room_error_redirect(message, endpoint="rooms", **values):
    flash(message)
    return redirect(url_for(endpoint, **values))


@app.route("/rooms", methods=["GET", "POST"])
def rooms():
    if not g.current_user:
        response = app.make_response(render_template(
            "rooms.html", unauthenticated=True, rooms_list=[], invites=[],
        ))
        response.headers["Cache-Control"] = "no-store"
        return response
    if request.method == "POST":
        if not valid_csrf_token():
            return room_error_redirect(i18n.t("表單已過期，請重新整理後再試。"))
        action = request.form.get("action", "")
        try:
            if action == "create":
                room_id = room_service.create_room(
                    config.auth_database_path(),
                    g.current_user["id"],
                    request.form.get("name", ""),
                )
                flash(i18n.t("房間已建立。"))
                return redirect(url_for("room_detail", room_id=room_id))
            if action == "accept_invite":
                room_service.respond_room_invite(
                    config.auth_database_path(),
                    request.form.get("invite_id", type=int),
                    g.current_user["id"],
                    True,
                )
                flash(i18n.t("已接受房間邀請。"))
            elif action == "decline_invite":
                room_service.respond_room_invite(
                    config.auth_database_path(),
                    request.form.get("invite_id", type=int),
                    g.current_user["id"],
                    False,
                )
                flash(i18n.t("已婉拒房間邀請。"))
            else:
                flash(i18n.t("無法辨識房間操作。"))
        except room_service.RoomError as error:
            flash(str(error))
        except sqlite3.Error:
            app.logger.exception("處理房間時無法存取資料庫")
            flash(i18n.t("伺服器暫時無法處理房間，請稍後再試。"))
        return redirect(url_for("rooms"))

    try:
        rooms_list, invites = room_service.get_rooms(
            config.auth_database_path(), g.current_user["id"]
        )
    except sqlite3.Error:
        app.logger.exception("讀取房間資料時無法存取資料庫")
        rooms_list, invites = [], []
        flash(i18n.t("暫時讀不到房間資料，請稍後再試。"))
    response = app.make_response(render_template(
        "rooms.html", unauthenticated=False,
        rooms_list=rooms_list, invites=invites,
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


def push_room_event(kind, room_id, poll_id=None, invitee_code=None):
    """群組事件的推播（app 關著也收得到）：查群組資料 → 推給成員，不推給做這件事的人自己。

    kind：room_invite（只推給被邀請的人，用 invitee_code 找）、poll_started、poll_closed（推給群組成員）。
    要在動作成功之後才呼叫；推播失敗只記錄在 log，不影響原本的動作。
    """
    try:
        info = room_service.push_info(config.auth_database_path(), room_id, poll_id)
        if info is None:
            return
        if kind == "room_invite":
            invitee_id = push_service.user_id_by_friend_code(config.auth_database_path(), invitee_code)
            user_ids = [invitee_id] if invitee_id else []
        else:
            user_ids = info["member_ids"]
        push_service.notify_room_event(
            config.auth_database_path(), kind, room_id, user_ids, info["name"], info["poll_title"],
            config.vapid_private_key(), config.vapid_subject(), actor_id=g.current_user["id"],
            poll_id=poll_id,   # 每個投票各自一則推播，點開跳到那個投票
        )
    except sqlite3.Error:
        app.logger.exception("群組推播時無法存取資料庫")


@app.route("/rooms/<int:room_id>", methods=["GET", "POST"])
def room_detail(room_id):
    if not g.current_user:
        return redirect(url_for("login"))
    if request.method == "POST":
        if not valid_csrf_token():
            return room_error_redirect(i18n.t("表單已過期，請重新整理後再試。"), "room_detail", room_id=room_id)
        action = request.form.get("action", "")
        try:
            if action == "invite":
                room_service.invite_friend(
                    config.auth_database_path(), room_id, g.current_user["id"],
                    request.form.get("friend_code", ""),
                )
                push_room_event("room_invite", room_id, invitee_code=request.form.get("friend_code", ""))
                flash(i18n.t("已送出房間邀請。"))
            elif action == "leave":
                room_service.leave_room(
                    config.auth_database_path(), room_id, g.current_user["id"]
                )
                flash(i18n.t("已離開房間。"))
                return redirect(url_for("rooms"))
            elif action == "dissolve":
                room_service.dissolve_room(
                    config.auth_database_path(), room_id, g.current_user["id"]
                )
                flash(i18n.t("房間已解散。"))
                return redirect(url_for("rooms"))
            else:
                flash(i18n.t("無法辨識房間操作。"))
        except room_service.RoomError as error:
            flash(str(error))
        except sqlite3.Error:
            app.logger.exception("處理房間成員時無法存取資料庫")
            flash(i18n.t("伺服器暫時無法處理房間成員，請稍後再試。"))
        return redirect(url_for("room_detail", room_id=room_id))

    try:
        data = room_service.get_room(
            config.auth_database_path(), room_id, g.current_user["id"]
        )
        polls = room_service.get_room_polls(
            config.auth_database_path(), room_id, g.current_user["id"]
        )
    except room_service.RoomError as error:
        flash(str(error))
        return redirect(url_for("rooms"))
    except sqlite3.Error:
        app.logger.exception("讀取房間內頁時無法存取資料庫")
        flash(i18n.t("暫時讀不到房間內容，請稍後再試。"))
        return redirect(url_for("rooms"))

    room = data["room"]
    try:
        df = load_restaurants()
        shop_by_id = {
            int(row["shop_id"]): shop_card(row)
            for _, row in df.iterrows()
        }
    except Exception:
        shop_by_id = {}
    for poll in polls:
        for option in poll["options"]:
            option["shop"] = shop_by_id.get(option["store_id"])
    friends = auth_service.get_friends(
        config.auth_database_path(), g.current_user["id"]
    ) if room["host_id"] == g.current_user["id"] else []
    response = app.make_response(render_template(
        "room_detail.html",
        room=room, members=data["members"], invites=data["invites"],
        polls=polls, friends=friends,
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/rooms/<int:room_id>/poll/create", methods=["GET", "POST"])
def create_room_poll(room_id):
    if not g.current_user:
        return redirect(url_for("login"))
    if request.method == "POST":
        if not valid_csrf_token():
            return room_error_redirect(i18n.t("表單已過期，請重新整理後再試。"), "create_room_poll", room_id=room_id)
        store_ids = request.form.getlist("store_id")
        try:
            df = load_restaurants()
            existing_store_ids = {
                int(value) for value in df["shop_id"].dropna().tolist()
            }
            invalid_store_ids = []
            for value in store_ids:
                try:
                    if int(value) not in existing_store_ids:
                        invalid_store_ids.append(value)
                except (TypeError, ValueError):
                    invalid_store_ids.append(value)
            if invalid_store_ids:
                raise room_service.RoomError("候選店家必須來自現有店家資料。")
            poll_id = room_service.create_poll(
                config.auth_database_path(), room_id, g.current_user["id"],
                request.form.get("title", ""),
                request.form.get("meal_time", ""),
                request.form.get("note", ""),
                store_ids,
            )
            push_room_event("poll_started", room_id, poll_id)
            flash(i18n.t("投票已發起。"))
            return redirect(url_for("room_detail", room_id=room_id))
        except room_service.RoomError as error:
            flash(str(error))
        except sqlite3.Error:
            app.logger.exception("建立投票時無法存取資料庫")
            flash(i18n.t("伺服器暫時無法建立投票，請稍後再試。"))
        return redirect(url_for("create_room_poll", room_id=room_id))

    try:
        # 房間成員都可以發起投票；不是成員的話 get_room 會丟出 RoomError
        data = room_service.get_room(
            config.auth_database_path(), room_id, g.current_user["id"]
        )
    except room_service.RoomError as error:
        flash(str(error))
        return redirect(url_for("rooms"))
    keyword = request.args.get("q", "").strip()[:40]
    try:
        df = load_restaurants()
        if keyword:
            df = df[df["name"].astype(str).str.contains(keyword, case=False, regex=False)]
        shops = [shop_card(row) for _, row in df.head(MAX_CARDS).iterrows()]
    except Exception:
        shops = []
    return render_template(
        "poll_create.html", room=data["room"], shops=shops, keyword=keyword,
    )


@app.route("/rooms/<int:room_id>/poll/<int:poll_id>/vote", methods=["POST"])
def cast_room_vote(room_id, poll_id):
    if not g.current_user:
        return jsonify(success=False, message=i18n.t("請先登入。")), 401
    if not valid_csrf_token():
        return jsonify(success=False, message=i18n.t("表單已過期，請重新整理後再試。")), 400
    try:
        room_service.cast_vote(
            config.auth_database_path(), room_id, poll_id,
            request.form.get("option_id", type=int),
            g.current_user["id"], request.form.get("choice", ""),
        )
        return jsonify(success=True, message=i18n.t("投票已更新。"))
    except room_service.RoomError as error:
        return jsonify(success=False, message=str(error)), 403
    except sqlite3.Error:
        app.logger.exception("寫入房間投票時無法存取資料庫")
        return jsonify(success=False, message=i18n.t("暫時無法寫入投票。")), 500


@app.route("/rooms/<int:room_id>/poll/<int:poll_id>/options", methods=["POST"])
def add_room_poll_options(room_id, poll_id):
    """投票進行中，成員新增候選店家（規則在 room_service.add_poll_options）。"""
    if not g.current_user:
        return redirect(url_for("login"))
    back = url_for("room_detail", room_id=room_id) + f"#poll-{poll_id}"   # 回到那個投票
    if not valid_csrf_token():
        flash(i18n.t("表單已過期，請重新整理後再試。"))
        return redirect(back)
    store_ids = request.form.getlist("store_id")
    try:
        # 跟發起投票一樣：店家 id 一定要是試算表裡真的有的店
        existing_store_ids = {
            int(value) for value in load_restaurants()["shop_id"].dropna().tolist()
        }
        for value in store_ids:
            if not str(value).isdigit() or int(value) not in existing_store_ids:
                raise room_service.RoomError(i18n.t("候選店家必須來自現有店家資料。"))
        added = room_service.add_poll_options(
            config.auth_database_path(), room_id, poll_id, g.current_user["id"], store_ids
        )
        flash(i18n.t("已新增 {n} 間候選店家。", n=added))
    except room_service.RoomError as error:
        flash(str(error))
    except sqlite3.Error:
        app.logger.exception("新增投票選項時無法存取資料庫")
        flash(i18n.t("伺服器暫時無法新增選項，請稍後再試。"))
    return redirect(back)


@app.route("/rooms/<int:room_id>/poll/<int:poll_id>/close", methods=["POST"])
def close_room_poll(room_id, poll_id):
    if not g.current_user:
        return redirect(url_for("login"))
    if not valid_csrf_token():
        return room_error_redirect(i18n.t("表單已過期，請重新整理後再試。"), "room_detail", room_id=room_id)
    try:
        room_service.close_poll(
            config.auth_database_path(), room_id, poll_id, g.current_user["id"]
        )
        push_room_event("poll_closed", room_id, poll_id)
        flash(i18n.t("投票已終止。"))
    except room_service.RoomError as error:
        flash(str(error))
    except sqlite3.Error:
        app.logger.exception("終止投票時無法存取資料庫")
        flash(i18n.t("伺服器暫時無法終止投票，請稍後再試。"))
    return redirect(url_for("room_detail", room_id=room_id))


@app.route("/rooms/<int:room_id>/poll/<int:poll_id>/tie", methods=["POST"])
def set_room_poll_tie(room_id, poll_id):
    if not g.current_user:
        return redirect(url_for("login"))
    if not valid_csrf_token():
        return room_error_redirect(i18n.t("表單已過期，請重新整理後再試。"), "room_detail", room_id=room_id)
    try:
        room_service.set_tie_winner(
            config.auth_database_path(), room_id, poll_id, g.current_user["id"],
            request.form.get("store_id", type=int),
        )
        flash(i18n.t("已指定勝出店家。"))
    except room_service.RoomError as error:
        flash(str(error))
    return redirect(url_for("room_detail", room_id=room_id))


@app.route("/api/notifications")
def api_notifications():
    if not g.current_user:
        return jsonify(success=False, message=i18n.t("請先登入。")), 401
    try:
        notifications, unread = room_service.get_notifications(
            config.auth_database_path(), g.current_user["id"]
        )
        # 好友對話的未讀訊息也放進 🔔：每位好友一項。
        # 這些不會被「全部標成已讀」清掉，要打開那位好友的對話框才算讀過
        chats = chat_service.get_unread_summary(
            config.auth_database_path(), g.current_user["id"]
        )
        unread += sum(item["count"] for item in chats)
        return jsonify(success=True, unread=unread, notifications=notifications, chats=chats)
    except sqlite3.Error:
        app.logger.exception("讀取通知時無法存取資料庫")
        return jsonify(success=False, message=i18n.t("暫時無法讀取通知。")), 500


@app.route("/api/notifications/read", methods=["POST"])
def mark_notifications_read():
    if not g.current_user:
        return jsonify(success=False, message=i18n.t("請先登入。")), 401
    if not valid_csrf_token():
        return jsonify(success=False, message=i18n.t("表單已過期，請重新整理後再試。")), 400
    try:
        room_service.mark_notifications_read(
            config.auth_database_path(), g.current_user["id"]
        )
        return jsonify(success=True, unread=0)
    except sqlite3.Error:
        app.logger.exception("更新通知已讀時無法存取資料庫")
        return jsonify(success=False, message=i18n.t("暫時無法更新通知。")), 500


@app.route("/friends", methods=["GET", "POST"])
def friends():
    tab = request.args.get("tab", "requests")
    if tab not in ("requests", "list", "add"):
        tab = "requests"

    if not g.current_user:
        response = app.make_response(render_template(
            "friends.html", unauthenticated=True, tab=tab, requests_list=[],
            friends_list=[], search_results=[], query="",
        ))
        response.headers["Cache-Control"] = "no-store"
        return response

    user_id = g.current_user["id"]
    if request.method == "POST":
        if not valid_csrf_token():
            flash(i18n.t("表單已過期，請重新整理後再試。"))
            return redirect(url_for("friends", tab=tab))
        action = request.form.get("action", "")
        try:
            if action == "send":
                auth_service.send_friend_request(
                    config.auth_database_path(), user_id, request.form.get("friend_code", "")
                )
                flash(i18n.t("已送出好友邀請。"))
                tab = "add"
            elif action in ("accept", "decline"):
                request_id = request.form.get("request_id", type=int)
                if request_id is None:
                    raise auth_service.FriendActionError("找不到這筆好友邀請。")
                auth_service.respond_to_friend_request(
                    config.auth_database_path(), request_id, user_id, action == "accept"
                )
                flash(i18n.t("已成為好友。") if action == "accept" else i18n.t("已拒絕好友邀請。"))
                tab = "requests"
            else:
                flash(i18n.t("無法辨識這個好友操作。"))
        except auth_service.FriendActionError as error:
            flash(str(error))
        except sqlite3.Error:
            app.logger.exception("處理好友邀請時無法存取使用者資料庫")
            flash(i18n.t("伺服器暫時無法處理好友操作，請稍後再試。"))
        return redirect(url_for("friends", tab=tab))

    query = request.args.get("q", "").strip()[:40] if tab == "add" else ""
    try:
        requests_list = auth_service.get_friend_requests(
            config.auth_database_path(), user_id
        ) if tab == "requests" else []
        friends_list = auth_service.get_friends(
            config.auth_database_path(), user_id
        ) if tab == "list" else []
        search_results = auth_service.search_users(
            config.auth_database_path(), user_id, query
        ) if query else []
    except sqlite3.Error:
        app.logger.exception("讀取好友資料時無法存取使用者資料庫")
        flash(i18n.t("暫時讀不到好友資料，請稍後再試。"))
        requests_list, friends_list, search_results = [], [], []
    # 好友對話的未讀數：{好友代碼: 幾則}，好友列表每一列的 💬 旁邊會顯示。
    # 分開 try：就算讀不到未讀數，好友列表也照常顯示
    try:
        unread_by_code = {
            item["friend_code"]: item["count"]
            for item in chat_service.get_unread_summary(config.auth_database_path(), user_id)
        }
    except sqlite3.Error:
        app.logger.exception("讀取好友未讀訊息數時無法存取使用者資料庫")
        unread_by_code = {}

    response = app.make_response(render_template(
        "friends.html", unauthenticated=False, tab=tab,
        requests_list=requests_list, friends_list=friends_list,
        search_results=search_results, query=query,
        unread_by_code=unread_by_code,
        unread_total=sum(unread_by_code.values()),
        chat_groups=chat_service.QUICK_MESSAGE_GROUPS,
        chat_emojis=chat_service.EMOJI_MESSAGES,
        recommend_shop_key=chat_service.RECOMMEND_SHOP_KEY,
        chat_picker_icons=chat_service.PICKER_ICONS,
        # 宿舍、系館選單（按鈕送出的代號是「前綴＋名稱」，例如 dorm_義齋）
        chat_places=[
            ("dorm", chat_service.DORM_KEY_PREFIX, chat_service.DORMS),
            ("dept", chat_service.DEPT_KEY_PREFIX, chat_service.DEPT_BUILDINGS),
        ],
        # 「要揪其他人嗎？」：收到這個回答後可以選好友，送出邀請的代號
        chat_pick_friend_key=chat_service.PICK_FRIEND_AFTER_KEY,
        chat_invite_key=chat_service.INVITE_GROUP_KEY,
        # 「??:?? 可以嗎？」的時間軸設定（chat.js 依這些數字畫時間軸、組出代號）
        chat_time=dict(
            prefix=chat_service.TIME_KEY_PREFIX,
            start=chat_service.TIME_PICKER_START,
            end=chat_service.TIME_PICKER_END,
            step=chat_service.TIME_STEP_MINUTES,
        ),
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/presence", methods=["POST"])
def api_presence():
    if not g.current_user:
        return jsonify(success=False, message=i18n.t("請先登入。")), 401
    if not valid_csrf_token():
        return jsonify(success=False, message=i18n.t("表單已過期，請重新整理後再試。")), 400
    try:
        auth_service.record_presence(config.auth_database_path(), g.current_user["id"])
    except sqlite3.Error:
        app.logger.exception("更新在線狀態時無法存取使用者資料庫")
        return jsonify(success=False, message=i18n.t("暫時無法更新在線狀態。")), 500
    response = jsonify(success=True)
    response.headers["Cache-Control"] = "no-store"
    return response


# ------------------------------------------------------------------
# 好友對話（點選式訊息）：邏輯在 chat_service.py，畫面在 static/chat.js
#   GET  /api/chat/<好友代碼>?after=N → 讀訊息（N = 瀏覽器已有的最後一則 id，只拿更新的）
#   POST /api/chat/<好友代碼>          → 送出一個選項（message_key），推薦店家時再加 shop_id
#   GET  /api/chat/shops              → 「推薦一間店」的店家清單（只有 id 和店名）
# 回傳 JSON，並加上 no-store，避免瀏覽器或手機拿到舊的對話
# ------------------------------------------------------------------
def no_store_json(status=200, **data):
    response = jsonify(**data)
    response.headers["Cache-Control"] = "no-store"
    return response, status


@app.route("/api/chat/shops")
def api_chat_shops():
    if not g.current_user:
        return no_store_json(401, success=False, message=i18n.t("請先登入。"))
    try:
        df = load_restaurants()
        shops = [
            {"id": int(row["shop_id"]), "name": str(row["name"])}
            for _, row in df.dropna(subset=["shop_id"]).iterrows()
        ]
    except Exception:
        app.logger.exception("讀取推薦店家清單失敗")
        return no_store_json(500, success=False, message=i18n.t("暫時讀不到店家資料。"))
    return no_store_json(success=True, shops=shops)


def chat_shop_name(shop_id):
    """確認 shop_id 是現有店家，回傳店名；找不到回傳 None。"""
    try:
        df = load_restaurants()
    except Exception:
        app.logger.exception("推薦店家時讀不到店家資料")
        raise chat_service.ChatError(i18n.t("暫時讀不到店家資料，請稍後再試。"))
    row = df[pd.to_numeric(df["shop_id"], errors="coerce") == shop_id]
    return None if row.empty else str(row.iloc[0]["name"])


@app.route("/api/chat/<friend_code>", methods=["GET", "POST"])
def api_chat(friend_code):
    if not g.current_user:
        return no_store_json(401, success=False, message=i18n.t("請先登入。"))
    user_id = g.current_user["id"]
    try:
        if request.method == "POST":
            if not valid_csrf_token():
                return no_store_json(400, success=False, message=i18n.t("表單已過期，請重新整理後再試。"))
            message_key = request.form.get("message_key", "")
            shop_id, shop_name = None, None
            if message_key == chat_service.RECOMMEND_SHOP_KEY:
                shop_id = request.form.get("shop_id", type=int)
                shop_name = chat_shop_name(shop_id) if shop_id is not None else None
                if shop_name is None:
                    raise chat_service.ChatError(i18n.t("找不到這間店，請重新選擇。"))
            sent = chat_service.send_message(
                config.auth_database_path(), user_id, friend_code,
                message_key, shop_id, shop_name,
            )
            # 推播通知對方（app 關著也收得到）；送不出去不影響這則訊息
            push_service.notify_friend_message(
                config.auth_database_path(), g.current_user, friend_code,
                config.vapid_private_key(), config.vapid_subject(),
            )
            return no_store_json(success=True, sent=sent)   # sent：剛送出的那則訊息

        friend, messages = chat_service.get_conversation(
            config.auth_database_path(), user_id, friend_code,
            request.args.get("after", 0, type=int),
        )
        return no_store_json(success=True, friend=friend, messages=messages)
    except chat_service.ChatError as error:
        return no_store_json(400, success=False, message=str(error))
    except sqlite3.Error:
        app.logger.exception("好友對話無法存取使用者資料庫")
        return no_store_json(500, success=False, message=i18n.t("伺服器暫時無法處理訊息，請稍後再試。"))


# ------------------------------------------------------------------
# 推播通知（Web Push）：邏輯在 push_service.py，按鈕在個人資料頁（static/push.js）
#   POST /api/push/subscribe   → 存這台裝置的訂閱資料（endpoint、p256dh、auth）
#   POST /api/push/unsubscribe → 關掉這台裝置的通知
# 只收推播服務給的資料，不收位置或其他個人資訊
# ------------------------------------------------------------------
@app.route("/api/push/subscribe", methods=["POST"])
def api_push_subscribe():
    if not g.current_user:
        return no_store_json(401, success=False, message=i18n.t("請先登入。"))
    if not valid_csrf_token():
        return no_store_json(400, success=False, message=i18n.t("表單已過期，請重新整理後再試。"))
    if not config.vapid_public_key():
        return no_store_json(400, success=False, message=i18n.t("推播通知尚未開放。"))
    try:
        push_service.save_subscription(
            config.auth_database_path(), g.current_user["id"],
            request.form.get("endpoint", ""), request.form.get("p256dh", ""),
            request.form.get("auth", ""), i18n.get_lang(),
        )
    except push_service.PushError as error:
        return no_store_json(400, success=False, message=str(error))
    except sqlite3.Error:
        app.logger.exception("儲存推播訂閱時無法存取使用者資料庫")
        return no_store_json(500, success=False, message=i18n.t("伺服器暫時無法處理，請稍後再試。"))
    return no_store_json(success=True)


@app.route("/api/push/unsubscribe", methods=["POST"])
def api_push_unsubscribe():
    if not g.current_user:
        return no_store_json(401, success=False, message=i18n.t("請先登入。"))
    if not valid_csrf_token():
        return no_store_json(400, success=False, message=i18n.t("表單已過期，請重新整理後再試。"))
    try:
        push_service.delete_subscription(
            config.auth_database_path(), g.current_user["id"], request.form.get("endpoint", "")
        )
    except sqlite3.Error:
        app.logger.exception("刪除推播訂閱時無法存取使用者資料庫")
        return no_store_json(500, success=False, message=i18n.t("伺服器暫時無法處理，請稍後再試。"))
    return no_store_json(success=True)


# ------------------------------------------------------------------
# 店家資訊頁（對應 app_pages/info.py）
# ------------------------------------------------------------------
def read_filters():
    """從網址讀出店家資訊頁的篩選條件。"""
    return {
        "keyword": request.args.get("q", "").strip(),
        "cat": request.args.get("cat") or None,
        "budget": request.args.get("budget", BUDGET_MAX, type=int),
        "only_open": request.args.get("only_open") == "1",
        "show_all": request.args.get("all") == "1",
    }


def filter_shops(df, f):
    """套用篩選條件，回傳符合的店家（跟 Streamlit 版一樣）。f 是 read_filters() 的結果。"""
    price_min = pd.to_numeric(df["price_min"], errors="coerce")
    result = df[price_min.isna() | (price_min <= f["budget"])]   # 價格缺漏的店不要被濾掉
    if f["cat"]:
        result = filter_by_tags(result, [f["cat"]])
    if f["keyword"]:
        # 店名、標籤、地區、建築物都能搜，不分大小寫
        search_cols = [c for c in ("name", "tags", "area", "building") if c in result.columns]
        hay = result[search_cols].fillna("").astype(str).agg(" ".join, axis=1)
        result = result[hay.str.contains(f["keyword"], case=False, regex=False)]
    if f["only_open"] and not result.empty:
        result = result[result.apply(lambda s: is_open_now(s) is True, axis=1)]
    return result


@app.route("/info")
def info():
    try:
        df = load_restaurants()
    except Exception:
        return render_template("message.html", label="Search",
                               message=i18n.t("暫時讀不到店家資料，請檢查網路連線後重新整理頁面。"))
    if df.empty:
        return render_template("message.html", label="Search", message=i18n.t("目前還沒有店家資料，請稍後再試。"))

    # Streamlit 用 st.session_state 記住篩選條件；網頁版改放在網址上，例如
    #   /info?q=牛肉&cat=台式&budget=150&only_open=1
    # 好處：按上一頁會回到上一個篩選結果，也可以把網址傳給朋友。
    f = read_filters()
    keyword, cat, budget, only_open, show_all = (
        f["keyword"], f["cat"], f["budget"], f["only_open"], f["show_all"])
    results_mode = bool(keyword or cat or budget < BUDGET_MAX or only_open or show_all)

    try:
        tags = list(all_tags(df))
    except Exception:
        tags = []

    page = dict(label="Search", keyword=keyword, cat=cat, budget=budget, only_open=only_open,
                show_all=show_all, results_mode=results_mode, budget_max=BUDGET_MAX,
                tags=[(t, ICONS.get(t, DEFAULT_ICON)) for t in tags],
                marquee_seconds=MARQUEE_SECONDS, fastest=FASTEST_SHOP, max_cards=MAX_CARDS,
                modes=recommend.mode_options(), mode=recommend.DEFAULT_MODE)   # 「幫我推薦」的模式按鈕

    if not results_mode:
        reviews = review_store.load_reviews()
        return render_template("info.html", hot=hot_shops(df, reviews),
                               review_error=review_store.last_error(), **page)

    result = filter_shops(df, f)
    unknown_price = int(pd.to_numeric(result["price_min"], errors="coerce").isna().sum())
    return render_template(
        "info.html",
        shops=attach_crowd([shop_card(s) for _, s in result.head(MAX_CARDS).iterrows()]),
        total=len(result), unknown_price=unknown_price,
        **page,
    )


# ------------------------------------------------------------------
# 單一店家頁：Google 即時資訊 + 評論
# （Streamlit 版是在卡片裡開關「顯示 Google 即時資訊」；網頁版改成點進來看，連結也能分享）
# ------------------------------------------------------------------
@app.route("/shop/<int:shop_id>")
def shop_detail(shop_id):
    df = load_restaurants()
    row = df[df["shop_id"] == shop_id]
    if row.empty:
        abort(404)
    shop = row.iloc[0]

    stats, recent = comment_data([shop_id])
    avg, count = stats.get(shop_id, (None, 0))
    comments = [dict(c, time=format_review_time(c["time"])) for c in recent.get(shop_id, [])]

    # 「熱門時段」統計圖（人潮回報階段 3）：計算在 report_service，這裡只負責拿結果。
    # 資料庫讀不到時 chart = None，模板就不顯示這張卡片，頁面其他部分照常
    try:
        chart = report_service.crowd_chart(shop, report_service.crowd_hourly_stats(shop_id))
    except Exception:
        app.logger.exception("讀取人潮時段統計失敗")
        chart = None

    return render_template(
        "shop.html",
        label="Search",
        shop=attach_crowd([shop_card(shop)])[0],
        google=get_place_details(shop.get("place_id"), i18n.get_lang()),   # 英文模式向 Google 要英文資料
        chart=chart,
        avg=avg, count=count, comments=comments,
        review_error=review_store.last_error(),
    )


# ------------------------------------------------------------------
# 3D 校園地圖
#   /map        ：頁面本身（templates/map.html），真正畫地圖的是 static/map3d.js
#   /api/shops  ：map3d.js 用 fetch 來拿店家資料（GeoJSON 格式，由 utils.shops_geojson 整理）
# 函式不叫 map()：map 是 Python 內建函式的名字，取一樣的名字會把它蓋掉
# ------------------------------------------------------------------
@app.route("/map")
def campus_map():
    return render_template("map.html", label="Map")


@app.route("/api/shops")
def api_shops():
    try:
        data = shops_geojson(load_restaurants())
    except Exception:
        return jsonify(error=i18n.t("暫時讀不到店家資料")), 500   # 500 = 伺服器這邊出問題
    return jsonify(data)


# ------------------------------------------------------------------
# 吃什麼骰子（對應 app_pages/dice.py）
# ------------------------------------------------------------------
DICE_BUDGET_MIN = 50       # 骰子頁預算滑桿：最小值
DICE_BUDGET_MAX = 300      #                最大值
DICE_BUDGET_DEFAULT = 150  #                預設值（跟 Streamlit 版一樣）


def dice_pool(df, tags, max_price, only_open, include_unknown):
    """依骰子頁的條件篩選店家，回傳「可以被抽到的店」。Roll 和轉盤共用這一套條件。"""
    price_min = pd.to_numeric(df["price_min"], errors="coerce")
    in_budget = price_min <= max_price
    if include_unknown:
        in_budget = in_budget | price_min.isna()   # | 是「或」：價格未知的店也算進來
    pool = filter_by_tags(df[in_budget], tags)      # tags 是空的 list 時 = 不篩選
    if only_open and not pool.empty:
        pool = pool[pool.apply(lambda s: is_open_now(s) is True, axis=1)]
    return pool


def roll_dice(df, tags, max_price, only_open, include_unknown):
    """依條件篩選店家，隨機抽一間。回傳那一列資料；沒有符合的店就回傳 None。
    （邏輯跟 app_pages/dice.py 的 Roll 按鈕相同；12/03 把篩選搬到 dice_pool，給轉盤共用）"""
    pool = dice_pool(df, tags, max_price, only_open, include_unknown)
    if pool.empty:
        return None
    return pool.sample(1).iloc[0]                   # sample(1)：隨機抽 1 列


def clamp_budget(value):
    """把預算轉成整數，並限制在骰子頁滑桿的範圍內；不是數字就用預設值。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return DICE_BUDGET_DEFAULT
    return max(DICE_BUDGET_MIN, min(value, DICE_BUDGET_MAX))


@app.route("/dice")
def dice():
    try:
        df = load_restaurants()
    except Exception:
        return render_template("message.html", label="No Idea?",
                               message=i18n.t("暫時讀不到店家資料，請檢查網路連線後重新整理頁面。"))
    if df is None or df.empty:
        return render_template("message.html", label="No Idea?", message=i18n.t("目前還沒有店家資料，請稍後再試。"))

    # 條件放在網址上，例如 /dice?tags=台式&tags=日式&budget=150&only_open=1&include_unknown=1&roll=1
    # getlist：同一個名字出現好幾次時（類別可複選），全部拿出來變成 list
    rolled = request.args.get("roll") == "1"        # 有按「Roll」才抽
    selected_tags = request.args.getlist("tags")
    budget = clamp_budget(request.args.get("budget", DICE_BUDGET_DEFAULT))   # 限制在滑桿範圍內
    only_open = request.args.get("only_open") == "1"
    # 沒打勾的 checkbox 不會出現在網址上，所以「第一次進來（還沒按 Roll）」時預設打勾，
    # 按過 Roll 之後才照網址上有沒有 include_unknown 決定。
    include_unknown = request.args.get("include_unknown") == "1" if rolled else True
    mode, _ = recommend.get_mode(request.args.get("mode"))   # 推薦模式（轉盤和推薦分數用）

    try:
        tag_options = list(all_tags(df))
        tag_error = False
    except Exception:
        tag_options, tag_error = [], True

    shop, empty, roll_error = None, False, False
    if rolled:
        try:
            picked = roll_dice(df, selected_tags, budget, only_open, include_unknown)
            if picked is None:
                empty = True
            else:
                # Roll 是完全隨機抽，抽到之後再幫這家店算推薦分數給使用者參考。
                # 伺服器不知道位置，先顯示不含距離的分數；瀏覽器知道位置後 recommend.js 會補上距離。
                shop = scored_card(picked, mode, budget)
        except Exception:
            roll_error = True

    return render_template(
        "dice.html", label="No Idea?",
        tags=[(t, ICONS.get(t, DEFAULT_ICON)) for t in tag_options],
        selected_tags=selected_tags, budget=budget,
        budget_min=DICE_BUDGET_MIN, budget_max=DICE_BUDGET_MAX,
        only_open=only_open, include_unknown=include_unknown,
        tag_error=tag_error, roll_error=roll_error, empty=empty, shop=shop,
        modes=recommend.mode_options(), mode=mode,
        note=i18n.t(NO_POSITION_NOTE) if shop else None,
    )


# ------------------------------------------------------------------
# 加權推薦（店家資訊頁「✨ 幫我推薦」、骰子頁「🎡 轉盤」共用）
#
# 照 CLAUDE.md 的規則，使用者位置只能留在瀏覽器，所以這兩個網址都「不收位置」：
#   1. 瀏覽器先跟 /api/recommend 要「符合條件的店」和不需要位置的分數（評價、預算符合度）
#   2. 瀏覽器自己用 FoodGeo 算距離符合度、加總、排名（轉盤還會在這一步抽籤）
#   3. 再跟 /api/recommend/cards 要排在前面那幾間（或抽中那一間）的卡片 HTML
# 網址參數：page=info（用店家資訊頁的篩選：q、cat、budget、only_open）
#          page=dice（用骰子頁的條件：tags、budget、only_open、include_unknown）
#          mode=balanced / hurry / quality / save
# ------------------------------------------------------------------
NO_POSITION_NOTE = "沒有取得你的位置，這次推薦分數不含距離（只看評價和預算）。"   # 顯示時用 i18n.t() 翻譯
REC_MAX_IDS = 20   # /api/recommend/cards 一次最多回傳幾間（跟 MAX_CARDS 一樣）


def scored_card(row, mode, budget):
    """店家卡片（shop_card）再加上推薦分數（rec），模板的 _rec_score.html 會畫成大字分數＋量尺。
    row 可以是還沒算分數的一列；這裡用全部評論算出評價、預算符合度。"""
    scored = recommend.partial_scores(pd.DataFrame([row]), review_store.load_reviews(), budget)
    card = shop_card(scored.iloc[0])
    card["rec"] = recommend.rec_view(scored.iloc[0], mode, budget)
    return card


def recommend_pool():
    """依網址參數 page，回傳 (符合條件的店, 預算)。預算 None = 不限（店家資訊頁滑桿拉到最右邊）。"""
    df = load_restaurants()
    if request.args.get("page") == "dice":
        budget = clamp_budget(request.args.get("budget"))
        pool = dice_pool(df, request.args.getlist("tags"), budget,
                         request.args.get("only_open") == "1", request.args.get("include_unknown") == "1")
        return pool, budget
    f = read_filters()
    return filter_shops(df, f), (None if f["budget"] >= BUDGET_MAX else f["budget"])


@app.route("/api/recommend")
def api_recommend():
    """回傳 {"weights": 三個權重, "candidates": [店家代號、名稱、座標、評價和預算符合度…]}。"""
    mode, _ = recommend.get_mode(request.args.get("mode"))
    try:
        pool, budget = recommend_pool()
        scored = recommend.partial_scores(pool, review_store.load_reviews(), budget)
    except Exception:
        return jsonify(error=i18n.t("暫時讀不到店家資料")), 500
    response = jsonify(weights=recommend.weights_of(mode), candidates=recommend.candidates(scored))
    response.headers["Cache-Control"] = "no-store"   # 評論隨時會變，不要讓瀏覽器存舊的結果
    return response


@app.route("/api/recommend/cards")
def api_recommend_cards():
    """依 ids（例如 ids=7,2,5）的順序，回傳那幾間店的卡片 HTML：{"html": "..."}。
    page=dice 只回傳第一間的骰子結果卡片；其他回傳店家資訊頁的卡片。"""
    mode, _ = recommend.get_mode(request.args.get("mode"))
    try:
        ids = [int(x) for x in request.args.get("ids", "").split(",") if x.strip()][:REC_MAX_IDS]
    except ValueError:
        return jsonify(error=i18n.t("店家代號格式不正確")), 400   # 400 = 請求內容有問題
    try:
        df = load_restaurants()
        _, budget = recommend_pool()
        rows = [df[df["shop_id"] == i].iloc[0] for i in ids if (df["shop_id"] == i).any()]
        if not rows:
            return jsonify(error=i18n.t("找不到這些店家")), 404
        cards = attach_crowd([scored_card(row, mode, budget) for row in rows])
        if request.args.get("page") == "dice":
            html = render_template("_dice_result.html", shop=cards[0], note=i18n.t(NO_POSITION_NOTE))
        else:
            html = render_template("_shop_cards.html", shops=cards)
    except Exception:
        return jsonify(error=i18n.t("暫時讀不到店家資料")), 500
    return jsonify(html=html)


# ------------------------------------------------------------------
# 評分留言（對應 app_pages/review.py）
# Streamlit 版分成「入口 / 寫評論 / 查評論」三個子畫面；網頁版合成一頁：
#   上面是寫評論的表單，下面是評論：
#   - 網址沒有 ?view → 顯示 Recently（最新幾則）
#   - 網址有 ?view=店家id → 顯示那家店的平均分數與全部評論
# ------------------------------------------------------------------
RECENT_LIMIT = 8   # Recently 最多顯示幾則


def parse_time(value):
    """逐筆解析時間，格式不同也各自處理；解析不了就回傳 NaT（pandas 的「沒有時間」）。
    （跟 app_pages/review.py 相同）"""
    try:
        t = pd.to_datetime(str(value).strip())
        if t is pd.NaT:
            return pd.NaT
        if t.tzinfo is not None:
            t = t.tz_convert("Asia/Taipei").tz_localize(None)
        return t
    except Exception:
        return pd.NaT


def latest_reviews(data, limit):
    """依時間由新到舊取前 limit 筆；時間解析失敗的排後面，同時間則後寫入的在前。
    （跟 app_pages/review.py 相同）"""
    data = data.copy()
    data["_t"] = data["time"].map(parse_time) if "time" in data.columns else pd.NaT
    data["_pos"] = range(len(data))
    data = data.sort_values(["_t", "_pos"], ascending=[False, False], na_position="last")
    return data.head(limit)


def parse_score(value):
    """把表單送來的評分文字轉成 1~5 的整數；空白、不是整數、超出範圍都回傳 None。
    以前用 request.form.get("score", 4, type=int)，亂填時會默默變成 4 顆星，所以改成自己檢查。"""
    try:
        score = int(str(value).strip())
    except (TypeError, ValueError):   # 例如 "abc"、"4.5"、沒送這個欄位（None → "None"）
        return None
    return score if 1 <= score <= 5 else None


def review_dicts(rows):
    """把評論表格轉成模板好用的 list of dict，時間順便換成顯示用的格式。"""
    return [dict(r, time=format_review_time(r["time"])) for r in rows.to_dict("records")]


@app.route("/review", methods=["GET", "POST"])
def review():
    try:
        shops = load_restaurants()
        id_to_name = dict(zip(shops["shop_id"].astype(int), shops["name"]))
    except Exception:
        return render_template("message.html", label="Review",
                               message=i18n.t("暫時讀不到店家資料，請檢查網路連線後重新整理頁面。"))
    if not id_to_name:
        return render_template("message.html", label="Review", message=i18n.t("目前還沒有店家資料，請稍後再試。"))

    # 表單上次填的內容（送出失敗時要填回去，使用者才不用重打）
    form = {"nickname": "", "score": 4, "comment": "", "open_today": ""}

    status = 200   # HTTP 狀態碼：200 = 正常；400 = 送來的請求有問題（例如 CSRF 驗證失敗）

    # ---------- 送出評論（POST） ----------
    if request.method == "POST":
        score = parse_score(request.form.get("score"))            # 不是 1~5 的整數 → None
        form = {
            "nickname": request.form.get("nickname", ""),
            "score": score if score is not None else 4,           # 只是把滑桿放回預設位置，不會拿去存
            "comment": request.form.get("comment", ""),
            "open_today": request.form.get("open_today", ""),     # 今天有營業嗎：yes / no / unsure / 沒選
        }
        shop_id = request.form.get("shop_id", type=int)           # 不是數字時 → None
        if not valid_csrf_token():
            # 表單裡沒有 csrf_token，或跟 session 裡的對不上（可能是別的網站偽造的請求，
            # 也可能是頁面開太久 session 過期）。不存評論，請使用者重新整理再送一次。
            ok, message = False, i18n.t("表單已過期，請重新整理後再試。")
            status = 400
        elif shop_id is None:
            ok, message = False, i18n.t("找不到這家餐廳")
        elif score is None:
            ok, message = False, i18n.t("評分必須是 1~5 的整數")
        else:
            try:
                # 暱稱照使用者輸入的傳進去（不自動補「匿名」），空白時 add_comment 會回傳錯誤訊息
                ok, message = add_comment(shop_id, form["nickname"], form["score"],
                                          form["comment"], session["session_key"])
            except Exception:
                ok, message = False, i18n.t("送出失敗，請檢查網路連線後再試一次。")
        flash(message)   # 取代 st.success / st.warning；base.html 會顯示出來
        if ok and request.form.get("open_today") == "no":
            # 評論勾了「今天沒營業」：另外寫一筆店家資料回報（營業時間），給組員確認營業時間是不是要改。
            # 超過限頻或 24 小時內重複時 report_service 會自動略過；就算回報寫入失敗，評論也已經存好了。
            try:
                report_service.report_closed_from_review(shop_id, report_context())
            except Exception:
                app.logger.exception("評論的「今天沒營業」回報寫入失敗")
        if ok:
            # 成功：redirect（叫瀏覽器重新用 GET 打開這個網址）。
            # 這樣使用者按重新整理時，只會重新「看」，不會再送出一次。
            return redirect(url_for("review", view=shop_id))
        # 失敗：不 redirect，直接往下畫頁面，剛剛填的內容會留在表單裡
        view = shop_id if shop_id in id_to_name else None
    else:
        view = request.args.get("view", type=int)
        if view not in id_to_name:   # 沒帶或帶了不存在的店 → 顯示 Recently
            view = None

    # ---------- 讀評論（GET 和送出失敗都會跑到這裡） ----------
    reviews = review_store.load_reviews()
    page = dict(label="Review", shops=list(id_to_name.items()), view=view, form=form,
                review_error=review_store.last_error())

    if view is None:
        recent = review_dicts(latest_reviews(reviews, RECENT_LIMIT))
        for r in recent:
            r["shop_name"] = id_to_name.get(r["shop_id"])     # 卡片上顯示是哪間店
        return render_template("review.html", recent=recent, **page), status

    shop_reviews = reviews[reviews["shop_id"] == view]
    avg = pd.to_numeric(shop_reviews["score"], errors="coerce").mean()
    return render_template(
        "review.html",
        view_name=id_to_name[view],
        count=len(shop_reviews),
        avg=None if pd.isna(avg) else round(avg, 1),
        comments=review_dicts(shop_reviews.iloc[::-1]),       # iloc[::-1]：倒過來，新的在上面
        **page,
    ), status


# ------------------------------------------------------------------
# 使用者回報（錯誤回報、店家資料有誤、建議新店）
#   驗證、限頻、防機器人的規則都在 report_service.py；資料存在 data/reports.db（report_store.py）
#   回報不用登入；有登入的話會順便記下 user_id
# ------------------------------------------------------------------
def report_context():
    """整理「這筆回報是誰、從哪裡來」給 report_service 用。

    裝置代碼（device_id）：第一次回報時產生一個隨機代碼存在 session（瀏覽器的 cookie 裡），
    之後同一個瀏覽器送的回報都是同一個代碼，限頻就靠它分辨。資料庫只存它的加鹽雜湊，不存原始代碼，也不存 IP。"""
    if "device_id" not in session:
        session["device_id"] = secrets.token_urlsafe(16)
    return {
        "device_id": session["device_id"],
        "user_id": g.current_user["id"] if g.current_user else None,
        "page_url": request.form.get("page_url"),
        "user_agent": request.headers.get("User-Agent", ""),   # 瀏覽器資訊，例如「iPhone Safari」，查跑版問題用
    }


def source_page():
    """回報表單的「來源頁」：網址有 ?page= 就用它，沒有就看瀏覽器帶的 Referer（從哪一頁點過來的）。
    只留站內的路徑（例如 /info?q=麵），其他網站的網址不收。"""
    page = request.args.get("page")
    if not page and request.referrer:
        parts = urlsplit(request.referrer)
        if parts.netloc == request.host:
            page = parts.path + (f"?{parts.query}" if parts.query else "")
    return report_service.clean_page_url(page) or ""


def report_page(template, status=200, **extra):
    """畫回報表單。form：上次填的內容（送出失敗時填回去）；form_token：防機器人的開始時間（每次重新產生）。"""
    return render_template(
        template, label="Report",
        form=request.form if request.method == "POST" else {},
        page_url=request.form.get("page_url", "") if request.method == "POST" else source_page(),
        form_token=report_service.make_form_token(),
        honeypot=report_service.HONEYPOT_FIELD,
        **extra,
    ), status


def handle_report(template, submit, **extra):
    """三種回報共用的 POST 流程：CSRF → report_service 驗證並存檔 → 成功就回到來源頁。"""
    if not valid_csrf_token():
        flash(i18n.t("表單已過期，請重新整理後再試。"))
        return report_page(template, 400, **extra)
    try:
        ok, message = submit(request.form, report_context())
    except Exception:
        app.logger.exception("儲存回報失敗")
        ok, message = False, i18n.t("目前無法儲存回報，請稍後再試")
    flash(message)
    if not ok:
        return report_page(template, 400, **extra)
    # 成功：跟評論一樣用 redirect，避免重新整理時重複送出；回到使用者原本在看的頁面
    return redirect(report_service.clean_page_url(request.form.get("page_url")) or url_for("home"))


@app.route("/report/bug", methods=["GET", "POST"])
def report_bug():
    extra = dict(bug_types=report_service.BUG_TYPES, len_bug=report_service.LEN_BUG,
                 len_contact=report_service.LEN_CONTACT)
    if request.method == "POST":
        return handle_report("report_bug.html", report_service.submit_bug, **extra)
    return report_page("report_bug.html", **extra)


@app.route("/report/shop/<int:shop_id>", methods=["GET", "POST"])
def report_shop(shop_id):
    try:
        df = load_restaurants()
    except Exception:
        return render_template("message.html", label="Report",
                               message=i18n.t("暫時讀不到店家資料，請檢查網路連線後重新整理頁面。"))
    row = df[df["shop_id"] == shop_id]
    if row.empty:
        abort(404)
    extra = dict(shop=shop_card(row.iloc[0]), fields=report_service.SHOP_FIELDS,
                 len_suggestion=report_service.LEN_SUGGESTION, len_contact=report_service.LEN_CONTACT,
                 # 從網址帶入預設的欄位，例如 /report/shop/3?field=營業時間
                 preset_field=request.args.get("field", ""))
    if request.method == "POST":
        submit = lambda form, ctx: report_service.submit_shop_fix(shop_id, form, ctx)   # noqa: E731
        return handle_report("report_shop.html", submit, **extra)
    return report_page("report_shop.html", **extra)


@app.route("/report/new-shop", methods=["GET", "POST"])
def report_new_shop():
    extra = dict(len_contact=report_service.LEN_CONTACT)
    if request.method == "POST":
        return handle_report("report_new_shop.html", report_service.submit_new_shop, **extra)
    return report_page("report_new_shop.html", **extra)


# ------------------------------------------------------------------
# 人潮回報（階段 2）：店家卡片和 /shop/<id> 的「現在人多嗎？」按鈕，由 static/crowd.js 用 fetch 送來
#   回傳 JSON：{"success": true/false, "message": "給使用者看的字", ...}
#   規則（營業判斷、限頻）在 report_service.submit_crowd；這裡不收、也不存任何位置
# ------------------------------------------------------------------
def crowd_error(message, status=400):
    return jsonify(success=False, message=message), status


@app.route("/api/crowd/<int:shop_id>", methods=["POST"])
def api_crowd(shop_id):
    """送出一筆人潮回報。表單欄位：csrf_token、level（1～3）、wait_minutes（選填）。
    成功時多回傳 report_id，讓 crowd.js 之後補填排隊分鐘數用。"""
    if not valid_csrf_token():
        return crowd_error(i18n.t("頁面已過期，請重新整理後再試。"))
    try:
        df = load_restaurants()
    except Exception:
        return crowd_error(i18n.t("暫時讀不到店家資料，請稍後再試。"), 500)
    row = df[df["shop_id"] == shop_id]
    if row.empty:
        return crowd_error(i18n.t("找不到這間店。"), 404)
    try:
        ok, message, report_id = report_service.submit_crowd(row.iloc[0], request.form, report_context())
    except Exception:
        app.logger.exception("儲存人潮回報失敗")
        return crowd_error(i18n.t("目前無法儲存回報，請稍後再試。"), 500)
    if not ok:
        return crowd_error(message)
    return jsonify(success=True, message=message, report_id=report_id)


@app.route("/api/crowd/reports/<int:report_id>/wait", methods=["POST"])
def api_crowd_wait(report_id):
    """補填剛剛那筆人潮回報的「排隊大約幾分鐘」。表單欄位：csrf_token、wait_minutes。"""
    if not valid_csrf_token():
        return crowd_error(i18n.t("頁面已過期，請重新整理後再試。"))
    try:
        ok, message = report_service.submit_crowd_wait(report_id, request.form, report_context())
    except Exception:
        app.logger.exception("補填排隊分鐘數失敗")
        return crowd_error(i18n.t("目前無法儲存，請稍後再試。"), 500)
    if not ok:
        return crowd_error(message)
    return jsonify(success=True, message=message)


# ------------------------------------------------------------------
# 回報後台：只有 .env 的 ADMIN_USERNAMES 裡、而且已登入的帳號進得來
#   其他人（包含沒登入的）一律回 404「找不到這個頁面」，連「這裡有後台」都不讓人知道
#   「已採用」只是記錄狀態，不會改 Google 試算表；試算表由組員自己去改
# ------------------------------------------------------------------
def require_admin():
    if not report_service.is_admin(g.current_user):
        abort(404)


def read_admin_filters():
    """後台的篩選條件。狀態預設只看 pending；選「全部」時網址是 status=all。"""
    kind = request.values.get("kind") or None
    status = request.values.get("status") or "pending"
    return (kind if kind in report_store.KINDS else None,
            status if status in report_store.STATUSES or status == "all" else "pending")


@app.route("/admin/reports")
def admin_reports():
    require_admin()
    kind, status = read_admin_filters()
    try:
        shops = load_restaurants()          # 用來顯示店名、試算表目前的值
    except Exception:
        shops = None                        # 讀不到試算表時，回報清單照樣顯示
    reports = report_service.admin_reports(kind=kind, status=None if status == "all" else status, shops=shops)
    return render_template(
        "admin_reports.html", label="Admin", reports=reports, kind=kind, status=status,
        pending=report_store.pending_count(), shops_ok=shops is not None,
        kind_labels=report_service.KIND_LABELS, status_labels=report_service.STATUS_LABELS,
    )


@app.route("/admin/reports/<int:report_id>", methods=["POST"])
def admin_update_report(report_id):
    require_admin()
    kind, status = read_admin_filters()
    if not valid_csrf_token():
        flash("表單已過期，請重新整理後再試。")
    else:
        ok, message = report_service.update_report(
            report_id, request.form.get("new_status", ""), request.form.get("admin_note", ""))
        flash(message)
    # 回到剛剛的篩選畫面（新觀念：url_for 的參數值是 None 時，不會出現在網址上）
    return redirect(url_for("admin_reports", kind=kind, status=status))


@app.errorhandler(404)
def not_found(e):
    return render_template("message.html", label=None, message=i18n.t("找不到這個頁面")), 404


if __name__ == "__main__":
    app.run(debug=True)
