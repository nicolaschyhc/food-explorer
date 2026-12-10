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
"""
import hmac
import math
import mimetypes
import secrets
import sqlite3
import uuid
from datetime import timedelta
from pathlib import Path

import pandas as pd
from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request, send_from_directory,
    session, url_for,
)

import auth_service
import config
import review_store
from places_api import get_place_details
from review_service import add_comment, comment_data
from utils import (
    all_tags, data_source, distance_text, filter_by_tags, format_closed_days, format_hours,
    format_review_time, is_open_now, load_restaurants, location_text, map_link,
    map_points, price_text, shops_geojson, sort_by_distance, split_tags,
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
    return bool(expected and submitted and hmac.compare_digest(expected, submitted))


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


@app.context_processor
def inject_globals():
    """讓每個模板都拿得到這些東西，不用每個函式各傳一次。"""
    return {
        "data_source": data_source(),
        "asset_url": asset_url,
        "current_user": g.current_user,
        "csrf_token": csrf_token,
    }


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


@app.route("/assets/<path:filename>")
def assets(filename):
    return send_from_directory(ASSET_DIR, filename)


def shop_card(shop):
    """把一列 pandas 資料整理成模板好用的 dict。
    模板裡不適合寫太多 Python 邏輯，所以先在這裡算好。"""
    note = shop.get("note")
    return {
        "id": int(shop["shop_id"]),
        "name": shop["name"],
        "open": is_open_now(shop),                    # True / False / None
        "tags": split_tags(shop["tags"]),
        "price": price_text(shop),
        "location": location_text(shop),
        "hours": format_hours(shop["hours"]),
        "closed": format_closed_days(shop["closed_days"]),
        "note": note if str(note) not in ("", "nan", "None") else None,
        "map_url": map_link(shop["name"], location_text(shop)),
        "points": map_points(pd.DataFrame([shop])),
        "has_place_id": pd.notna(shop.get("place_id")) and bool(str(shop.get("place_id")).strip()),
        # 依距離排序時才會有 distance_m 欄位；其他頁面拿到的是 None，模板就不顯示
        "distance": distance_text(shop.get("distance_m")),
    }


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
            return auth_error("register.html", "表單已過期，請重新整理後再試。")
        password = request.form.get("password", "")
        if password != request.form.get("confirm_password", ""):
            return auth_error("register.html", "兩次輸入的密碼不一致。")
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
            return auth_error("register.html", "伺服器暫時無法處理註冊，請稍後再試。", 500)
        if is_auth_ajax():
            return jsonify(success=True, message="註冊成功，請使用新帳號登入。", redirect=url_for("login"))
        flash("註冊成功，請使用新帳號登入。")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user:
        return redirect(url_for("home"))
    if request.method == "POST":
        if not valid_csrf_token():
            return auth_error("login.html", "表單已過期，請重新整理後再試。")
        try:
            user = auth_service.authenticate_user(
                config.auth_database_path(),
                request.form.get("username", ""),
                request.form.get("password", ""),
            )
        except sqlite3.Error:
            app.logger.exception("登入時無法存取使用者資料庫")
            return auth_error("login.html", "伺服器暫時無法處理登入，請稍後再試。", 500)
        if user is None:
            return auth_error("login.html", "帳號或密碼錯誤。", 401)
        session.clear()
        session["user_id"] = user["id"]
        session.permanent = True
        if is_auth_ajax():
            return jsonify(success=True, message="登入成功。", redirect=url_for("home"))
        flash("登入成功。")
        return redirect(url_for("home"))
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    if not valid_csrf_token():
        flash("表單已過期，請重新整理後再試。")
        return redirect(url_for("home"))
    session.clear()
    flash("已登出。")
    return redirect(url_for("home"))


# ------------------------------------------------------------------
# 店家資訊頁（對應 app_pages/info.py）
# ------------------------------------------------------------------
def read_filters():
    """從網址讀出店家資訊頁的篩選條件（/info 和 /info/nearby 共用）。"""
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


def read_position(data):
    """從 POST 來的 JSON 讀出 (緯度, 經度)；格式不對或超出範圍就回傳 None。"""
    try:
        lat, lon = float(data["lat"]), float(data["lon"])
    except (TypeError, KeyError, ValueError):
        return None
    # math.isfinite：排除 NaN、無限大這種「是數字但不合理」的值
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


@app.route("/info")
def info():
    try:
        df = load_restaurants()
    except Exception:
        return render_template("message.html", label="Search",
                               message="暫時讀不到店家資料，請檢查網路連線後重新整理頁面。")
    if df.empty:
        return render_template("message.html", label="Search", message="目前還沒有店家資料，請稍後再試。")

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
                marquee_seconds=MARQUEE_SECONDS, fastest=FASTEST_SHOP)

    if not results_mode:
        reviews = review_store.load_reviews()
        return render_template("info.html", hot=hot_shops(df, reviews),
                               review_error=review_store.last_error(), **page)

    result = filter_shops(df, f)
    unknown_price = int(pd.to_numeric(result["price_min"], errors="coerce").isna().sum())
    return render_template(
        "info.html",
        shops=[shop_card(s) for _, s in result.head(MAX_CARDS).iterrows()],
        total=len(result), unknown_price=unknown_price, max_cards=MAX_CARDS,
        **page,
    )


# ------------------------------------------------------------------
# 依距離排序（店家資訊頁的「📍 依距離排序」按鈕，static/geo.js 會呼叫）
#   網址：POST /info/nearby?q=牛肉&cat=台式…（篩選條件跟 /info 一樣放網址上）
#   內容：{"lat": 24.7961, "lon": 120.9967}（使用者位置）
#   回傳：{"html": "排好序的店家卡片"}
#
# 隱私：位置放在 POST 的內容裡，不放網址上，所以伺服器的存取紀錄（只記網址）不會留下位置。
#       這個函式也不會把位置存進 session、試算表或檔案，算完距離就丟掉。
# ------------------------------------------------------------------
@app.route("/info/nearby", methods=["POST"])
def info_nearby():
    position = read_position(request.get_json(silent=True) or {})
    if position is None:
        return jsonify(error="位置資料格式不正確"), 400   # 400 = 請求內容有問題
    try:
        result = filter_shops(load_restaurants(), read_filters())
        result = sort_by_distance(result, *position)        # *position：把 (緯度, 經度) 拆成兩個參數
        html = render_template("_shop_cards.html",
                               shops=[shop_card(s) for _, s in result.head(MAX_CARDS).iterrows()])
    except Exception:
        return jsonify(error="暫時讀不到店家資料"), 500
    response = jsonify(html=html)
    response.headers["Cache-Control"] = "no-store"   # 叫瀏覽器和中間的伺服器都不要存這份回應
    return response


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

    return render_template(
        "shop.html",
        label="Search",
        shop=shop_card(shop),
        google=get_place_details(shop.get("place_id")),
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
        return jsonify(error="暫時讀不到店家資料"), 500   # 500 = 伺服器這邊出問題
    return jsonify(data)


# ------------------------------------------------------------------
# 吃什麼骰子（對應 app_pages/dice.py）
# ------------------------------------------------------------------
DICE_BUDGET_MIN = 50       # 骰子頁預算滑桿：最小值
DICE_BUDGET_MAX = 300      #                最大值
DICE_BUDGET_DEFAULT = 150  #                預設值（跟 Streamlit 版一樣）


def roll_dice(df, tags, max_price, only_open, include_unknown):
    """依條件篩選店家，隨機抽一間。回傳那一列資料；沒有符合的店就回傳 None。
    （邏輯跟 app_pages/dice.py 的 Roll 按鈕相同，只是搬成函式，方便跟畫面分開）"""
    price_min = pd.to_numeric(df["price_min"], errors="coerce")
    in_budget = price_min <= max_price
    if include_unknown:
        in_budget = in_budget | price_min.isna()   # | 是「或」：價格未知的店也算進來
    pool = filter_by_tags(df[in_budget], tags)      # tags 是空的 list 時 = 不篩選
    if only_open and not pool.empty:
        pool = pool[pool.apply(lambda s: is_open_now(s) is True, axis=1)]
    if pool.empty:
        return None
    return pool.sample(1).iloc[0]                   # sample(1)：隨機抽 1 列


@app.route("/dice")
def dice():
    try:
        df = load_restaurants()
    except Exception:
        return render_template("message.html", label="No Idea?",
                               message="暫時讀不到店家資料，請檢查網路連線後重新整理頁面。")
    if df is None or df.empty:
        return render_template("message.html", label="No Idea?", message="目前還沒有店家資料，請稍後再試。")

    # 條件放在網址上，例如 /dice?tags=台式&tags=日式&budget=150&only_open=1&include_unknown=1&roll=1
    # getlist：同一個名字出現好幾次時（類別可複選），全部拿出來變成 list
    rolled = request.args.get("roll") == "1"        # 有按「Roll」才抽
    selected_tags = request.args.getlist("tags")
    budget = request.args.get("budget", DICE_BUDGET_DEFAULT, type=int)
    budget = max(DICE_BUDGET_MIN, min(budget, DICE_BUDGET_MAX))   # 限制在滑桿範圍內
    only_open = request.args.get("only_open") == "1"
    # 沒打勾的 checkbox 不會出現在網址上，所以「第一次進來（還沒按 Roll）」時預設打勾，
    # 按過 Roll 之後才照網址上有沒有 include_unknown 決定。
    include_unknown = request.args.get("include_unknown") == "1" if rolled else True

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
                shop = shop_card(picked)            # 整理成模板好用的 dict（含地圖 points）
        except Exception:
            roll_error = True

    return render_template(
        "dice.html", label="No Idea?",
        tags=[(t, ICONS.get(t, DEFAULT_ICON)) for t in tag_options],
        selected_tags=selected_tags, budget=budget,
        budget_min=DICE_BUDGET_MIN, budget_max=DICE_BUDGET_MAX,
        only_open=only_open, include_unknown=include_unknown,
        tag_error=tag_error, roll_error=roll_error, empty=empty, shop=shop,
    )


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
                               message="暫時讀不到店家資料，請檢查網路連線後重新整理頁面。")
    if not id_to_name:
        return render_template("message.html", label="Review", message="目前還沒有店家資料，請稍後再試。")

    # 表單上次填的內容（送出失敗時要填回去，使用者才不用重打）
    form = {"nickname": "", "score": 4, "comment": ""}

    # ---------- 送出評論（POST） ----------
    if request.method == "POST":
        form = {
            "nickname": request.form.get("nickname", ""),
            "score": request.form.get("score", 4, type=int),     # 不是數字時 → 用預設 4
            "comment": request.form.get("comment", ""),
        }
        shop_id = request.form.get("shop_id", type=int)           # 不是數字時 → None
        if shop_id is None:
            ok, message = False, "找不到這家餐廳"
        else:
            try:
                # 暱稱照使用者輸入的傳進去（不自動補「匿名」），空白時 add_comment 會回傳錯誤訊息
                ok, message = add_comment(shop_id, form["nickname"], form["score"],
                                          form["comment"], session["session_key"])
            except Exception:
                ok, message = False, "送出失敗，請檢查網路連線後再試一次。"
        flash(message)   # 取代 st.success / st.warning；base.html 會顯示出來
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
        return render_template("review.html", recent=recent, **page)

    shop_reviews = reviews[reviews["shop_id"] == view]
    avg = pd.to_numeric(shop_reviews["score"], errors="coerce").mean()
    return render_template(
        "review.html",
        view_name=id_to_name[view],
        count=len(shop_reviews),
        avg=None if pd.isna(avg) else round(avg, 1),
        comments=review_dicts(shop_reviews.iloc[::-1]),       # iloc[::-1]：倒過來，新的在上面
        **page,
    )


@app.errorhandler(404)
def not_found(e):
    return render_template("message.html", label=None, message="找不到這個頁面"), 404


if __name__ == "__main__":
    app.run(debug=True)
