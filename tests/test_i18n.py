"""多國語言（i18n.py、/lang/<代碼>、base.html 的 <html lang> 和 window.I18N）的自動測試。

執行（在專案根目錄）：
    python -m unittest tests.test_i18n -v

用暫存的使用者資料庫，不會碰到真正的資料。
"""
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 讓 tests/ 裡 import 得到專案的檔案
from datetime import timedelta  # noqa: E402

import pandas as pd  # noqa: E402

import app as food_app  # noqa: E402
import auth_service  # noqa: E402
import chat_service  # noqa: E402
import i18n  # noqa: E402
import places_api  # noqa: E402
import recommend  # noqa: E402
import report_service  # noqa: E402
import report_store  # noqa: E402
import room_service  # noqa: E402
import utils  # noqa: E402
from time_utils import now_utc, utc_text  # noqa: E402

EN_FILE = Path(__file__).resolve().parent.parent / "translations" / "en.json"
PLACEHOLDER = re.compile(r"\{(\w*)\}")   # 找出 {n}、{name} 這種佔位符


class TranslationFileTests(unittest.TestCase):
    """translations/en.json 本身要寫對。"""

    def test_en_json_is_valid(self):
        with open(EN_FILE, encoding="utf-8") as f:
            data = json.load(f)   # 不是正確的 JSON 這行就會出錯
        self.assertIsInstance(data, dict)
        for source, target in data.items():
            self.assertIsInstance(source, str)
            for variant in self.variants(source, target):
                self.assertIsInstance(variant, str)
                self.assertTrue(variant.strip(), f"「{source}」的英文是空的")

    def variants(self, source, target):
        """一般翻譯是一個字串；分單複數的翻譯是 {"one": ..., "other": ...}，兩句都要檢查。"""
        if isinstance(target, dict):
            self.assertEqual(set(target), {"one", "other"}, f"「{source}」的單複數要剛好有 one 和 other")
            self.assertIn("{n}", source, f"「{source}」分單複數，句子裡要有 {{n}}")
            return [target["one"], target["other"]]
        return [target]

    def test_placeholders_match(self):
        # 中文有 {n}，英文也要有 {n}，不然填不進數字
        with open(EN_FILE, encoding="utf-8") as f:
            data = json.load(f)
        for source, target in data.items():
            for variant in self.variants(source, target):
                self.assertEqual(sorted(PLACEHOLDER.findall(source)), sorted(PLACEHOLDER.findall(variant)),
                                 f"「{source}」和「{variant}」的佔位符不一樣")


class TranslateTests(unittest.TestCase):
    """translate() 的翻譯、退回中文、佔位符。用假的字典測，不受 en.json 內容影響。"""

    def setUp(self):
        fake = {"en": {"找店家": "Explore", "{n} 間店": "{n} places", "壞掉的句子 {n}": "Broken {m}"}}
        self.patch = patch.object(i18n, "TRANSLATIONS", fake)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_translates_when_found(self):
        self.assertEqual(i18n.translate("找店家", "en"), "Explore")

    def test_falls_back_to_chinese(self):
        self.assertEqual(i18n.translate("還沒翻譯的句子", "en"), "還沒翻譯的句子")

    def test_chinese_mode_returns_original(self):
        self.assertEqual(i18n.translate("找店家", "zh-Hant"), "找店家")

    def test_placeholder(self):
        self.assertEqual(i18n.translate("{n} 間店", "en", n=3), "3 places")
        self.assertEqual(i18n.translate("{n} 間店", "zh-Hant", n=3), "3 間店")
        self.assertEqual(i18n.translate("沒翻譯的 {n} 間店", "en", n=5), "沒翻譯的 5 間店")

    def test_broken_translation_falls_back(self):
        # 英文的佔位符打錯（{m}）時不能讓網頁出錯，退回中文
        self.assertEqual(i18n.translate("壞掉的句子 {n}", "en", n=1), "壞掉的句子 1")

    def test_placeholder_named_text(self):
        # 佔位符叫 {text}、{lang} 也可以（i18n.translate 的參數用了「/」，不會撞名）
        self.assertEqual(i18n.translate("{text}：{lang}", "zh-Hant", text="人少", lang="中文"), "人少：中文")
        self.assertEqual(i18n.t("{text}", text="ok"), "ok")

    def test_context_key(self):
        # 「評分|表單欄位」：有翻譯用翻譯；沒有翻譯（中文）只顯示「|」前面的字
        with patch.object(i18n, "TRANSLATIONS", {"en": {"評分|表單欄位": "Rating", "評分": "Reviews"}}):
            self.assertEqual(i18n.translate("評分|表單欄位", "en"), "Rating")
            self.assertEqual(i18n.translate("評分", "en"), "Reviews")
            self.assertEqual(i18n.translate("評分|表單欄位", "zh-Hant"), "評分")
            self.assertEqual(i18n.translate("{n} 分|說明", "zh-Hant", n=3), "3 分")

    def test_plural(self):
        fake = {"en": {"{n} 則評論": {"one": "{n} review", "other": "{n} reviews"}}}
        with patch.object(i18n, "TRANSLATIONS", fake):
            self.assertEqual(i18n.translate("{n} 則評論", "en", n=1), "1 review")
            self.assertEqual(i18n.translate("{n} 則評論", "en", n=2), "2 reviews")
            self.assertEqual(i18n.translate("{n} 則評論", "en", n=0), "0 reviews")
            self.assertEqual(i18n.translate("{n} 則評論", "zh-Hant", n=1), "1 則評論")

    def test_text_with_braces_without_kwargs(self):
        # 沒傳變數時不做替換，原文裡的大括號照樣顯示
        self.assertEqual(i18n.translate("{n} 間店", "en"), "{n} places")


class LanguageHelperTests(unittest.TestCase):
    def test_normalize_lang(self):
        self.assertEqual(i18n.normalize_lang("en"), "en")
        self.assertEqual(i18n.normalize_lang("zh-Hant"), "zh-Hant")
        for bad in (None, "", "fr", "EN", "<script>"):
            self.assertEqual(i18n.normalize_lang(bad), "zh-Hant")

    def test_get_lang_outside_request(self):
        self.assertEqual(i18n.get_lang(), "zh-Hant")

    def test_safe_next_url(self):
        self.assertEqual(i18n.safe_next_url("/info?only_open=1"), "/info?only_open=1")
        self.assertEqual(i18n.safe_next_url("/profile"), "/profile")
        for bad in (None, "", "//evil.com", "/\\evil.com", "https://evil.com",
                    "javascript:alert(1)", "evil.com", "/ok\r\nSet-Cookie: x=1"):
            self.assertEqual(i18n.safe_next_url(bad), "/", f"{bad!r} 應該被擋掉")


class LanguageRouteTests(unittest.TestCase):
    """/lang/<代碼> 路由，以及頁面上的 <html lang>、window.I18N、切換連結。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = os.path.join(self.temp_dir.name, "users.sqlite3")
        self.database_path_patch = patch("app.config.auth_database_path", return_value=self.database_path)
        self.database_path_patch.start()
        auth_service.init_db(self.database_path)
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        self.database_path_patch.stop()
        self.temp_dir.cleanup()

    def lang_cookie(self):
        cookie = self.client.get_cookie("lang")
        return cookie.value if cookie else None

    def test_switch_sets_cookie_and_redirects(self):
        response = self.client.get("/lang/en?next=/offline")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/offline")
        self.assertEqual(self.lang_cookie(), "en")
        set_cookie = response.headers["Set-Cookie"]
        self.assertIn("Max-Age=31536000", set_cookie)   # 一年
        self.assertIn("SameSite=Lax", set_cookie)

    def test_switch_keeps_query_string(self):
        response = self.client.get("/lang/en", query_string={"next": "/info?only_open=1"})
        self.assertEqual(response.headers["Location"], "/info?only_open=1")

    def test_unsafe_next_goes_home(self):
        for bad in ("//evil.com", "https://evil.com/", "/\\evil.com", ""):
            response = self.client.get("/lang/en", query_string={"next": bad})
            self.assertEqual(response.headers["Location"], "/", f"{bad!r} 應該導回首頁")
        response = self.client.get("/lang/en")   # 沒有 next
        self.assertEqual(response.headers["Location"], "/")

    def test_unsupported_language_is_404(self):
        response = self.client.get("/lang/fr?next=/offline")
        self.assertEqual(response.status_code, 404)
        self.assertIsNone(self.lang_cookie())

    def test_default_page_is_chinese(self):
        html = self.client.get("/offline").get_data(as_text=True)
        self.assertIn('<html lang="zh-Hant">', html)
        self.assertIn("window.I18N = {};", html)            # 繁中模式字典是空的
        self.assertIn("/lang/en?next=", html)                # 側邊欄的切換連結指向英文
        self.assertIn(">繁體中文</span>", html)

    def test_english_page_after_switch(self):
        self.client.get("/lang/en?next=/offline")
        html = self.client.get("/offline").get_data(as_text=True)   # 重新整理後還記得
        self.assertIn('<html lang="en">', html)
        self.assertIn('"Switch language"', html)            # window.I18N 有英文字典
        self.assertIn('title="Switch language"', html)      # 有翻譯的文字變英文
        self.assertIn("/lang/zh-Hant?next=", html)           # 切換連結改成指向繁中
        self.assertIn(">English</span>", html)
        self.assertIn("連不上網站", html)                    # 沒翻譯的文字照常顯示中文

    def test_switch_back_to_chinese(self):
        self.client.get("/lang/en?next=/offline")
        self.client.get("/lang/zh-Hant?next=/offline")
        html = self.client.get("/offline").get_data(as_text=True)
        self.assertIn('<html lang="zh-Hant">', html)

    def test_bad_cookie_is_chinese(self):
        self.client.set_cookie("lang", "fr")
        html = self.client.get("/offline").get_data(as_text=True)
        self.assertIn('<html lang="zh-Hant">', html)

    def visible_text(self, html):
        """拿掉 window.I18N（裡面本來就有中文鑰匙）和故意不翻的「語言 Language」，剩下的才是畫面上的字。"""
        html = re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)
        return html.replace("語言 Language", "")

    def test_home_page_in_english(self):
        # 階段 1：英文模式下，外框（頁首、底部導覽列、側邊欄、頁尾）和首頁不能有中文
        self.client.get("/lang/en?next=/")
        html = self.client.get("/").get_data(as_text=True)
        for english in ("What to eat today?", "Explore", "Decide", "Campus map", "Log in / Sign up",
                        "Report a problem", 'aria-label="Open menu"', "Let&#39;s pick"):
            self.assertIn(english, html)
        leftover = re.findall(r"[\u4e00-\u9fff]+", self.visible_text(html))
        self.assertEqual(leftover, [], f"英文模式的首頁還有中文：{leftover}")

    def test_home_page_in_chinese(self):
        html = self.client.get("/").get_data(as_text=True)
        for chinese in ("今天吃哪一間？", "找店家", "幫我決定", "校園地圖", "登入／註冊", "回報問題", "開始抽"):
            self.assertIn(chinese, html)
        self.assertNotIn("Explore", html)

    def test_profile_page_has_switch(self):
        user = auth_service.register_user(self.database_path, "tester", "測試同學", "safePass123")
        with self.client.session_transaction() as browser_session:
            browser_session["user_id"] = user["id"]
        html = self.client.get("/profile").get_data(as_text=True)
        self.assertIn("/lang/en?next=/profile", html)
        self.client.get("/lang/en?next=/profile")
        html = self.client.get("/profile").get_data(as_text=True)
        self.assertIn('<html lang="en">', html)
        self.assertIn("/lang/zh-Hant?next=/profile", html)



def in_lang(lang):
    """假裝有一個「帶著 lang cookie」的網頁請求，讓 i18n.get_lang() 讀得到語言。
    test_request_context：Flask 提供的測試工具，不用真的開網頁就能模擬一個請求。"""
    return food_app.app.test_request_context("/", headers={"Cookie": f"lang={lang}"})


class PythonTextTests(unittest.TestCase):
    """階段 2a：Python 產生、顯示在店家卡片上的文字。"""

    SHOP = {"price_min": 80, "price_max": 120, "hours": "11:00-14:00", "closed_days": "六,日",
            "address": None, "area": "清大校內", "building": "小吃部"}

    def test_utils_text_in_english(self):
        with in_lang("en"):
            self.assertEqual(utils.price_text(self.SHOP), "NT$80–120")
            self.assertEqual(utils.price_text({"price_min": 80, "price_max": None}), "From NT$80")
            self.assertEqual(utils.price_text({}), "Price N/A")
            self.assertEqual(utils.format_hours(None), "N/A")
            self.assertEqual(utils.format_closed_days("六,日"), "Sat, Sun")
            self.assertEqual(utils.location_label(self.SHOP), "NTHU campus 小吃部")   # 建築名稱不翻
            self.assertEqual(utils.note_text("可外送；價格暫定"), "Delivery available; Prices tentative")
            self.assertEqual(utils.note_text("可外送；組員寫的新備註"), "Delivery available; 組員寫的新備註")

    def test_utils_text_in_chinese(self):
        with in_lang("zh-Hant"):
            self.assertEqual(utils.price_text(self.SHOP), "80–120 元")
            self.assertEqual(utils.format_closed_days("六,日"), "週六、週日")
            self.assertEqual(utils.location_label(self.SHOP), "清大校內 小吃部")
            self.assertEqual(utils.note_text("可外送；價格暫定"), "可外送；價格暫定")
            self.assertIsNone(utils.note_text(float("nan")))
        # Google 地圖的搜尋網址一律用中文（location_text 不翻）
        with in_lang("en"):
            self.assertEqual(utils.location_text(self.SHOP), "清大校內 小吃部")

    def test_rec_view_in_english(self):
        shop = pd.Series({"rating_score": 0.8, "budget_score": 1.0, "avg_rating": 4.5, "review_count": 12,
                          "price_min": 80, "price_max": 120, "lat": None, "lon": None})
        with in_lang("en"):
            view = recommend.rec_view(shop, "hurry", 150)
        self.assertEqual(view["mode_label"], "In a hurry")
        texts = {bar["key"]: bar["text"] for bar in view["bars"]}
        self.assertEqual(texts["rating"], "4.5 (12 reviews)")
        self.assertEqual(texts["budget"], "NT$80–120 / max NT$150")
        self.assertEqual([bar["label"] for bar in view["bars"]], ["Distance", "Rating", "Budget"])

    def test_crowd_messages_in_english(self):
        with in_lang("en"):
            ok, message, _ = report_service.submit_crowd({"shop_id": 1}, {"level": "9"}, {"device_id": "x"})
        self.assertFalse(ok)
        self.assertEqual(message, "Please choose Quiet, Moderate or Busy")


class ReviewErrorLanguageTests(unittest.TestCase):
    """review_store 讀取失敗的提示：存的是原因，讀出來時才翻譯（不會因為某個人的語言而固定成英文）。"""

    def test_last_error_follows_language(self):
        import review_store
        with patch.object(review_store, "_read_all", side_effect=OSError("disk error")):
            review_store.load_reviews()
        try:
            with in_lang("en"):
                self.assertEqual(review_store.last_error(), "Can't load reviews right now: disk error")
            with in_lang("zh-Hant"):
                self.assertEqual(review_store.last_error(), "暫時讀不到評論：disk error")
        finally:
            review_store._state["error"] = None


class CrowdCacheLanguageTests(unittest.TestCase):
    """人潮標籤有 60 秒快取：中文、英文輪流看同一間店，不能互相污染。"""

    def setUp(self):
        report_service.clear_crowd_cache()
        minutes_ago = lambda m: utc_text(now_utc() - timedelta(minutes=m))   # noqa: E731
        rows = [{"shop_id": 1, "level": 1, "wait_minutes": None, "created_at": minutes_ago(m), "device_hash": d}
                for m, d in ((3, "A"), (5, "B"))]
        self.patch = patch.object(report_store, "crowd_since", return_value=rows)
        self.spy = self.patch.start()

    def tearDown(self):
        self.patch.stop()
        report_service.clear_crowd_cache()

    def test_languages_do_not_mix(self):
        with in_lang("zh-Hant"):
            zh1 = report_service.crowd_labels([1])[1]
        with in_lang("en"):
            en = report_service.crowd_labels([1])[1]
        with in_lang("zh-Hant"):
            zh2 = report_service.crowd_labels([1])[1]
        self.assertEqual(self.spy.call_count, 1)   # 後兩次都用快取，沒有重查
        self.assertEqual(zh1["text"], "人少")
        self.assertEqual(zh1["meta"], "2 人回報 · 最近一筆 3 分鐘前")
        self.assertEqual(en["text"], "Quiet")
        self.assertEqual(en["meta"], "2 reports · latest 3 min ago")
        self.assertEqual(zh2, zh1)                  # 英文看過之後，中文還是中文


class PlacesCacheLanguageTests(unittest.TestCase):
    """Google 即時資訊的快取依語言分開存，而且英文模式向 Google 要英文。"""

    def setUp(self):
        places_api._cache.clear()

    def tearDown(self):
        places_api._cache.clear()

    def test_cache_per_language(self):
        def fake_get(url, headers, params, timeout):
            class Response:
                status_code = 200
                def json(self):   # noqa: E301
                    return {"language": params["languageCode"]}
            return Response()

        with patch.object(places_api.config, "places_api_key", return_value="test-key"), \
                patch.object(places_api.requests, "get", side_effect=fake_get) as get:
            self.assertEqual(places_api.get_place_details("abc", "zh-Hant"), {"language": "zh-TW"})
            self.assertEqual(places_api.get_place_details("abc", "en"), {"language": "en"})
            self.assertEqual(places_api.get_place_details("abc", "zh-Hant"), {"language": "zh-TW"})
            self.assertEqual(get.call_count, 2)   # 第三次用中文的快取


class EnglishMessageRouteTests(unittest.TestCase):
    """app.py 送出的訊息在英文模式是英文。"""

    def setUp(self):
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def test_crowd_api_message(self):
        self.client.set_cookie("lang", "en")
        response = self.client.post("/api/crowd/1", data={"level": "1"})   # 沒有 csrf_token
        self.assertEqual(response.get_json()["message"], "This page has expired. Please refresh and try again.")

    def test_not_found_page(self):
        self.client.set_cookie("lang", "en")
        html = self.client.get("/no-such-page").get_data(as_text=True)
        self.assertIn("Page not found", html)



# 假的店家資料：店名用英文，這樣「畫面上不能有中文」才檢查得出來（店名本來就不翻譯）
FAKE_SHOPS = pd.DataFrame({
    "shop_id": [1, 2], "name": ["Test Bento", "Test Noodles"], "tags": ["台式;便當", "麵類"],
    "hours": ["00:00-23:59", None], "closed_days": ["日", None], "price_min": [80, None],
    "price_max": [120, None], "address": [None, None], "area": ["清大校內", "校外"],
    "building": [None, None], "note": ["價格暫定", None], "place_id": [None, None],
    "lat": [24.79, None], "lon": [120.99, None],
})


class ShopPagesEnglishTests(unittest.TestCase):
    """階段 2b：英文模式下，找店家的搜尋結果和店家頁沒有中文。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REPORTS_DB_PATH"] = str(Path(self.tmp.name) / "reports.db")
        os.environ["REVIEWS_DB_PATH"] = str(Path(self.tmp.name) / "reviews.db")
        self.patches = [patch("app.load_restaurants", return_value=FAKE_SHOPS.copy()),
                        patch("review_service.load_restaurants", return_value=FAKE_SHOPS.copy())]
        for p in self.patches:
            p.start()
        report_service.clear_crowd_cache()
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()
        self.client.set_cookie("lang", "en")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        del os.environ["REPORTS_DB_PATH"], os.environ["REVIEWS_DB_PATH"]
        report_service.clear_crowd_cache()
        self.tmp.cleanup()

    def chinese_in(self, html):
        """畫面上剩下的中文：拿掉 window.I18N 字典、故意不翻的「語言 Language」，
        以及表單送出的 value（類別按鈕的 value 是中文標籤，給程式篩選用，畫面上看不到）。"""
        html = re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)
        html = re.sub(r'value="[^"]*"', "", html)
        return re.findall(r"[\u4e00-\u9fff]+", html.replace("語言 Language", ""))

    def section(self, html, start_marker, end_marker):
        start = html.index(start_marker)
        return html[start:html.index(end_marker, start)]

    def test_search_results_in_english(self):
        html = self.client.get("/info?all=1").get_data(as_text=True)
        for english in ("Taiwanese, Bento", "NT$80–120", "Open now", "Location", "NTHU campus",
                        "Prices tentative", "Busy right now?", "Quiet", "Report wrong info", "2 places",
                        "Under NT$<output", "No map location for this place yet"):
            self.assertIn(english, html)
        self.assertIn("Recommend for me", html)     # 2c：「幫我推薦」面板
        self.assertEqual(self.chinese_in(html), [])

    def test_shop_page_in_english(self):
        html = self.client.get("/shop/1").get_data(as_text=True)
        for english in ("Category: Taiwanese / Bento", "Price: NT$80–120", "Closed: Sun", "Popular times",
                        "No reviews yet. Be the first!", "Write a review"):
            self.assertIn(english, html)
        self.assertEqual(self.chinese_in(html), [])

    def test_dice_page_in_english(self):
        # 階段 2c：幫我決定頁，含擲骰子的結果卡片
        html = self.client.get("/dice?roll=1&budget=300&include_unknown=1").get_data(as_text=True)
        for english in ("Can&#39;t decide?", "Max budget: NT$<output", "Weighted wheel", "Roll the dice",
                        "Recommendation mode", "Balanced", "Today, let&#39;s eat at", "pts", "mode score"):
            self.assertIn(english, html)
        self.assertEqual(self.chinese_in(html), [])

    def test_recommend_cards_in_english(self):
        # 轉盤停下後，wheel.js 跟這支 API 要結果卡片；「幫我推薦」也是
        for page in ("dice", "info"):
            data = self.client.get(f"/api/recommend/cards?ids=1&page={page}&mode=quality").get_json()
            self.assertIn("Treat myself mode score", data["html"])
            self.assertEqual(self.chinese_in(data["html"]), [], page)

    def test_review_page_in_english(self):
        # 階段 2d：評分留言頁（最新評論、單一店家兩種畫面）
        for path in ("/review", "/review?view=1"):
            html = self.client.get(path).get_data(as_text=True)
            for english in ("Share your thoughts", "Nickname", "Rating", "Open today? (optional)", "Submit", "5 stars"):
                self.assertIn(english, html)
            self.assertEqual(self.chinese_in(html), [], path)

    def test_review_flash_in_english(self):
        # 送出失敗（暱稱空白）的提示是英文，剛剛填的留言會留在表單裡
        self.client.get("/review")
        with self.client.session_transaction() as browser_session:
            token = browser_session["_csrf_token"]
        html = self.client.post("/review", data={"csrf_token": token, "shop_id": "1", "nickname": "",
                                                 "score": "5", "comment": "good"}).get_data(as_text=True)
        self.assertIn("Nickname is required (max 20 characters)", html)

    def test_map_and_message_pages_in_english(self):
        html = self.client.get("/map").get_data(as_text=True)
        for english in ("Campus map", "NTHU &amp; NYCU Guangfu", "All places", "View the place list"):
            self.assertIn(english, html)
        self.assertEqual(self.chinese_in(html), [])
        html = self.client.get("/no-such-page").get_data(as_text=True)
        self.assertIn("Go to home", html)
        self.assertEqual(self.chinese_in(html), [])

    def test_chinese_still_works(self):
        self.client.set_cookie("lang", "zh-Hant")
        html = self.client.get("/info?all=1").get_data(as_text=True)
        for chinese in ("台式、便當", "80–120 元", "營業中", "位置", "清大校內", "價格暫定", "現在人多嗎？", "共 2 間店",
                        '預算 <output id="budget_out">'):
            self.assertIn(chinese, html)


class MarkupPlaceholderTests(unittest.TestCase):
    """句子裡放 HTML 元素（Markup）時，HTML 保留、其他值照樣跳脫。"""

    def test_markup_kept_and_text_escaped(self):
        from markupsafe import Markup
        with patch.object(i18n, "TRANSLATIONS", {"en": {"預算 {amount} 元內": "Under <b>NT$</b>{amount}"}}):
            result = i18n.translate("預算 {amount} 元內", "en", amount=Markup("<output>150</output>"))
            self.assertEqual(str(result), "Under &lt;b&gt;NT$&lt;/b&gt;<output>150</output>")
            plain = i18n.translate("{n} 間店", "en", n="<script>")
            self.assertEqual(plain, "{n} 間店".format(n="<script>"))   # 沒有 Markup 時照舊回傳一般字串，交給 Jinja 跳脫


if __name__ == "__main__":
    unittest.main()


class SocialLanguageTests(unittest.TestCase):
    """階段 3a：帳號、好友、聊天、房間的訊息在英文模式是英文；資料庫存的東西不受語言影響。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.temp_dir.name, "users.sqlite3")
        auth_service.init_db(self.db)
        room_service.init_db(self.db)
        chat_service.init_db(self.db)
        self.alice = auth_service.register_user(self.db, "alice", "小艾", "safePass123")
        self.bob = auth_service.register_user(self.db, "bob", "小柏", "safePass123")
        auth_service.send_friend_request(self.db, self.alice["id"], self.bob["friend_code"])
        request_id = auth_service.get_friend_requests(self.db, self.bob["id"])[0]["id"]
        auth_service.respond_to_friend_request(self.db, request_id, self.bob["id"], True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def error_text(self, error_class, func, *args):
        with self.assertRaises(error_class) as caught:
            func(*args)
        return str(caught.exception)

    def test_service_errors_follow_language(self):
        with in_lang("en"):
            self.assertEqual(
                self.error_text(auth_service.AuthValidationError, auth_service.validate_registration, "a b", "x", "safePass123"),
                "Username must be 2–20 characters with no spaces.")
            self.assertEqual(
                self.error_text(auth_service.FriendActionError, auth_service.send_friend_request, self.db, self.alice["id"], self.alice["friend_code"]),
                "You can't add yourself as a friend.")
            self.assertEqual(
                self.error_text(room_service.RoomError, room_service.create_room, self.db, self.alice["id"], ""),
                "Please enter a group name.")
        with in_lang("zh-Hant"):
            self.assertEqual(
                self.error_text(room_service.RoomError, room_service.create_room, self.db, self.alice["id"], ""),
                "請輸入房間名稱。")

    def test_chat_message_shown_in_readers_language(self):
        chat_service.send_message(self.db, self.alice["id"], self.bob["friend_code"], "invite_meal")
        with in_lang("en"):
            _, messages = chat_service.get_conversation(self.db, self.bob["id"], self.alice["friend_code"])
        self.assertEqual(messages[-1]["text"], "Want to grab a meal?")
        with in_lang("zh-Hant"):
            _, messages = chat_service.get_conversation(self.db, self.alice["id"], self.bob["friend_code"])
        self.assertEqual(messages[-1]["text"], "要一起吃飯嗎？")
        # 資料庫只存代號，沒有存任何一種語言的句子
        connection = sqlite3.connect(self.db)
        stored = connection.execute("SELECT message_key FROM friend_messages").fetchone()[0]
        connection.close()
        self.assertEqual(stored, "invite_meal")

    def test_notification_built_when_read(self):
        room_id = room_service.create_room(self.db, self.alice["id"], "午餐團")
        room_service.invite_friend(self.db, room_id, self.alice["id"], self.bob["friend_code"])
        with in_lang("en"):
            items, unread = room_service.get_notifications(self.db, self.bob["id"])
        self.assertEqual(unread, 1)
        self.assertEqual(items[0]["message"], "You're invited to join 午餐團")   # 房間名稱不翻
        self.assertNotIn("room_name", items[0])
        with in_lang("zh-Hant"):
            items, _ = room_service.get_notifications(self.db, self.bob["id"])
        self.assertEqual(items[0]["message"], "午餐團 收到一則房間邀請")

    def test_old_notification_falls_back_to_stored_text(self):
        connection = sqlite3.connect(self.db)
        connection.execute(
            "INSERT INTO notifications (user_id, type, message) VALUES (?, 'poll_closed', ?)",
            (self.bob["id"], "舊房間 的投票已結束"),
        )
        connection.commit()
        connection.close()
        with in_lang("en"):
            items, _ = room_service.get_notifications(self.db, self.bob["id"])
        self.assertEqual(items[0]["message"], "舊房間 的投票已結束")

    def test_api_message_in_english(self):
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        client = food_app.app.test_client()
        client.set_cookie("lang", "en")
        response = client.get("/api/notifications")   # 沒登入
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["message"], "Please log in first.")


class AccountPagesEnglishTests(unittest.TestCase):
    """階段 3b：登入、註冊、個人資料頁在英文模式沒有中文。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = os.path.join(self.temp_dir.name, "users.sqlite3")
        self.database_path_patch = patch("app.config.auth_database_path", return_value=self.database_path)
        self.database_path_patch.start()
        auth_service.init_db(self.database_path)
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        self.database_path_patch.stop()
        self.temp_dir.cleanup()

    def chinese_in(self, html):
        html = re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)
        return re.findall(r"[\u4e00-\u9fff]+", html.replace("語言 Language", ""))

    def page(self, path):
        """拿掉 window.I18N 字典（裡面本來就有英文和中文），剩下的才是畫面上的東西。"""
        html = self.client.get(path).get_data(as_text=True)
        return re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)

    def log_in(self, display_name):
        user = auth_service.register_user(self.database_path, "tester", display_name, "safePass123")
        with self.client.session_transaction() as browser_session:
            browser_session["user_id"] = user["id"]

    def test_login_and_register_in_english(self):
        self.client.set_cookie("lang", "en")
        login = self.page("/login")
        self.assertIn('placeholder="Username"', login)
        self.assertIn('aria-label="Show password"', login)
        self.assertEqual(self.chinese_in(login), [])
        register = self.page("/register")
        self.assertIn("At least 8 characters, with letters and numbers", register)
        self.assertIn('placeholder="Confirm password"', register)
        self.assertEqual(self.chinese_in(register), [])

    def test_login_error_in_english(self):
        self.client.set_cookie("lang", "en")
        with self.client.session_transaction() as browser_session:
            browser_session["_csrf_token"] = "token"
        response = self.client.post(
            "/login", data={"csrf_token": "token", "username": "nobody", "password": "wrongPass1"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["message"], "Incorrect username or password.")

    def test_profile_in_english(self):
        self.log_in("Tester")   # 顯示名稱用英文，才檢查得出畫面上有沒有中文
        self.client.set_cookie("lang", "en")
        html = self.page("/profile")
        for english in ("Change display name", "Save password", "My friends", "<strong>0 friends</strong>", "Log out"):
            self.assertIn(english, html)
        self.assertEqual(self.chinese_in(html), [])

    def test_profile_in_chinese(self):
        self.log_in("測試同學")
        html = self.page("/profile")
        self.assertIn("好友 <strong>0 人</strong>", html)
        self.assertIn("變更顯示名稱", html)


class FriendsPageEnglishTests(unittest.TestCase):
    """階段 3c：好友頁（含對話框、通知）在英文模式沒有中文；顯示名稱不翻。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = os.path.join(self.temp_dir.name, "users.sqlite3")
        self.database_path_patch = patch("app.config.auth_database_path", return_value=self.database_path)
        self.database_path_patch.start()
        auth_service.init_db(self.database_path)
        room_service.init_db(self.database_path)
        chat_service.init_db(self.database_path)
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()
        db = self.database_path
        self.alice = auth_service.register_user(db, "alice", "Alice", "safePass123")
        self.bob = auth_service.register_user(db, "bob", "Bob", "safePass123")
        self.carol = auth_service.register_user(db, "carol", "Carol", "safePass123")
        auth_service.send_friend_request(db, self.alice["id"], self.bob["friend_code"])
        request_id = auth_service.get_friend_requests(db, self.bob["id"])[0]["id"]
        auth_service.respond_to_friend_request(db, request_id, self.bob["id"], True)
        auth_service.send_friend_request(db, self.carol["id"], self.alice["friend_code"])   # 待處理的邀請
        chat_service.send_message(db, self.bob["id"], self.alice["friend_code"], "invite_meal")
        with self.client.session_transaction() as browser_session:
            browser_session["user_id"] = self.alice["id"]

    def tearDown(self):
        self.database_path_patch.stop()
        self.temp_dir.cleanup()

    def chinese_in(self, html):
        html = re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)
        return re.findall(r"[\u4e00-\u9fff]+", html.replace("語言 Language", ""))

    def test_friend_tabs_in_english(self):
        self.client.set_cookie("lang", "en")
        expected = {
            "list": ("Messages", "Group chat", "Offline", 'aria-label="Chat with Bob, 1 unread"',
                     "Want to grab a meal?", "Recommend a place…", "No messages yet"),
            "requests": ('aria-label="Accept friend request from Carol"', "Decline"),
            "add": ("Search by friend code or part of a display name.", 'placeholder="Friend code or display name"'),
        }
        for tab, words in expected.items():
            html = self.client.get(f"/friends?tab={tab}").get_data(as_text=True)
            html = re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)   # 字典裡本來就有英文，先拿掉
            for english in words:
                self.assertIn(english, html, f"tab={tab}")
            # 對話框的宿舍、系館選單：建築名稱照規則不翻譯（按鈕文字和代號都是中文），先拿掉再檢查
            for name in chat_service.DORMS + chat_service.DEPT_BUILDINGS:
                html = html.replace(name, "")
            self.assertEqual(self.chinese_in(html), [], f"tab={tab}")

    def test_friend_list_in_chinese(self):
        html = self.client.get("/friends?tab=list").get_data(as_text=True)
        for chinese in ("好友私訊", "離線", 'aria-label="和 Bob 對話，1 則未讀"', "要一起吃飯嗎？", "推薦一間店…"):
            self.assertIn(chinese, html)


class RoomPagesEnglishTests(unittest.TestCase):
    """階段 3d：群組（房間）列表、房間內頁、發起投票頁在英文模式沒有中文；房間名稱、店名不翻。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db = self.database_path = os.path.join(self.temp_dir.name, "users.sqlite3")
        self.patches = [patch("app.config.auth_database_path", return_value=db),
                        patch("app.load_restaurants", return_value=FAKE_SHOPS.copy())]
        for p in self.patches:
            p.start()
        auth_service.init_db(db)
        room_service.init_db(db)
        chat_service.init_db(db)
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()
        self.alice = auth_service.register_user(db, "alice", "Alice", "safePass123")
        self.bob = auth_service.register_user(db, "bob", "Bob", "safePass123")
        auth_service.send_friend_request(db, self.alice["id"], self.bob["friend_code"])
        request_id = auth_service.get_friend_requests(db, self.bob["id"])[0]["id"]
        auth_service.respond_to_friend_request(db, request_id, self.bob["id"], True)
        self.room_id = room_service.create_room(db, self.alice["id"], "Lunch Club")
        room_service.create_poll(db, self.room_id, self.alice["id"], "Friday lunch", "12:00", "", [1, 2])
        room_service.invite_friend(db, self.room_id, self.alice["id"], self.bob["friend_code"])
        self.client.set_cookie("lang", "en")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp_dir.cleanup()

    def log_in(self, user):
        with self.client.session_transaction() as browser_session:
            browser_session["user_id"] = user["id"]

    def page(self, path):
        html = self.client.get(path).get_data(as_text=True)
        return re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)

    def chinese_in(self, html):
        return re.findall(r"[\u4e00-\u9fff]+", html.replace("語言 Language", ""))

    def test_room_list_in_english(self):
        self.log_in(self.bob)   # Bob 有一個待處理的房間邀請
        html = self.page("/rooms")
        for english in ("Group invites", "Alice invited you", "Accept", "Decline", "New group", "e.g. Wednesday lunch"):
            self.assertIn(english, html)
        self.assertEqual(self.chinese_in(html), [])
        self.log_in(self.alice)
        html = self.page("/rooms")
        self.assertIn("1/20 member", html)
        self.assertIn("Voting", html)
        self.assertEqual(self.chinese_in(html), [])

    def test_room_detail_in_english(self):
        self.log_in(self.alice)
        html = self.page(f"/rooms/{self.room_id}")
        for english in ("Members", "1/20", "Start a poll", "Invite friends", "Active", "Meal at 12:00",
                        "0/1 voted", "Taiwanese / Bento", "Yes 0", "No 0", ">Yes</button>", ">No</button>",
                        "End poll", "Delete group"):
            self.assertIn(english, html)
        self.assertEqual(self.chinese_in(html), [])

    def test_poll_create_in_english(self):
        self.log_in(self.alice)
        html = self.page(f"/rooms/{self.room_id}/poll/create")
        for english in ("Options (1 to 10 places)", "Meal time (optional)", "Taiwanese, Bento", "View details for Test Bento"):
            self.assertIn(english, html)
        self.assertEqual(self.chinese_in(html), [])

    def test_room_detail_in_chinese(self):
        self.client.set_cookie("lang", "zh-Hant")
        self.log_in(self.alice)
        html = self.page(f"/rooms/{self.room_id}")
        for chinese in ("成員", "1/20 人", "用餐 12:00", "已投票 0/1 人", "附議 0", ">附議</button>", ">拒絕</button>"):
            self.assertIn(chinese, html)
        self.assertNotIn("覆議", html)


class ReportMessageLanguageTests(unittest.TestCase):
    """階段 4a：回報表單的驗證、限頻、成功訊息在英文模式是英文；資料庫存的選項值維持中文。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["REPORTS_DB_PATH"] = os.path.join(self.tmp.name, "reports.db")
        report_store.init_db()

    def tearDown(self):
        del os.environ["REPORTS_DB_PATH"]
        self.tmp.cleanup()

    def form(self, **fields):
        data = {"form_token": report_service.make_form_token(time.time() - 60), "website": ""}
        data.update(fields)
        return data

    def ctx(self):
        return {"device_id": "device-en", "user_id": None, "page_url": "/info", "user_agent": "test"}

    def test_validation_in_english(self):
        with in_lang("en"):
            self.assertEqual(report_service.submit_bug(self.form(bug_type="亂填"), self.ctx()),
                             (False, "Please choose a problem type"))
            self.assertEqual(report_service.submit_bug(self.form(bug_type="畫面跑版", description="壞了"), self.ctx()),
                             (False, "Description needs 10–500 characters (currently 2)"))
            ok, message = report_service.submit_new_shop(self.form(shop_name="", place="x"), self.ctx())
            self.assertEqual(message, "Place name is required and can be at most 50 characters")
        with in_lang("zh-Hant"):
            ok, message = report_service.submit_bug(self.form(bug_type="畫面跑版", description="壞了"), self.ctx())
            self.assertEqual(message, "問題描述需要 10～500 字（目前 2 字）")
            # 選填的聯絡方式太長：只說不能超過，不能說「必填」
            long_contact = self.form(bug_type="畫面跑版", description="骰子頁的按鈕按了沒有反應", contact="x" * 101)
            self.assertEqual(report_service.submit_bug(long_contact, self.ctx())[1], "聯絡方式不能超過 100 字")
        with in_lang("en"):
            self.assertEqual(report_service.submit_bug(long_contact, self.ctx())[1],
                             "Contact can be at most 100 characters")

    def test_success_and_limit_in_english(self):
        with in_lang("en"):
            ok, message = report_service.submit_shop_fix(1, self.form(field="價位", suggestion="漲到 120 元"), self.ctx())
            self.assertTrue(ok)
            self.assertEqual(message, "Thanks, we got your report! We'll update the info after checking it.")
            ok, message = report_service.submit_shop_fix(1, self.form(field="價位", suggestion="漲到 130 元"), self.ctx())
            self.assertFalse(ok)
            self.assertIn("You already reported “Price” for this place in the last 24 hours", message)
            # 機器人（honeypot 有填）看到一樣的成功句子
            bot = self.form(field="價位", suggestion="漲到 120 元", website="spam")
            self.assertEqual(report_service.submit_shop_fix(1, bot, self.ctx())[1],
                             "Thanks, we got your report! We'll update the info after checking it.")
        # 存進資料庫的「哪裡不對」還是中文（後台和程式判斷用）
        connection = sqlite3.connect(os.environ["REPORTS_DB_PATH"])
        try:
            stored = connection.execute("SELECT field FROM feedback_reports").fetchall()
        finally:
            connection.close()
        self.assertEqual(stored, [("價位",)])


class ReportPagesEnglishTests(unittest.TestCase):
    """階段 4b：三個回報頁在英文模式沒有中文（選項的 value 除外）；離線頁中英並列。"""

    def setUp(self):
        self.patch = patch("app.load_restaurants", return_value=FAKE_SHOPS.copy())
        self.patch.start()
        food_app.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = food_app.app.test_client()

    def tearDown(self):
        self.patch.stop()

    def page(self, path):
        html = self.client.get(path).get_data(as_text=True)
        return re.sub(r"<script>window\.I18N = .*?</script>", "", html, flags=re.S)

    def chinese_in(self, html):
        """畫面上剩下的中文：選單的 value 是中文（資料庫用），畫面上看不到，所以先拿掉。"""
        html = re.sub(r'value="[^"]*"', "", html)
        return re.findall(r"[\u4e00-\u9fff]+", html.replace("語言 Language", ""))

    def test_report_pages_in_english(self):
        self.client.set_cookie("lang", "en")
        expected = {
            "/report/bug?page=/info": ("Problem type", '<option value="畫面跑版" >Layout looks broken</option>',
                                      "Description (10–500 characters)", "From page: /info",
                                      "We don&#39;t record your location or IP.", "Know a place we haven&#39;t listed?"),
            "/report/shop/1": ("What&#39;s wrong", '<option value="營業時間" >Hours</option>', "Current info",
                               "Price: NT$80–120", "Mon–Fri 11:00-20:00", "← Back to place"),
            "/report/new-shop": ("Place name", "Category (optional)", "e.g. bento, noodles, drinks"),
        }
        for path, words in expected.items():
            html = self.page(path)
            for english in words:
                self.assertIn(english, html, path)
            self.assertEqual(self.chinese_in(html), [], path)

    def test_report_page_in_chinese(self):
        html = self.page("/report/shop/1")
        for chinese in ("哪裡不對", '<option value="營業時間" >營業時間</option>', "目前資料", "一～五 11:00-20:00"):
            self.assertIn(chinese, html)

    def test_offline_page_is_bilingual(self):
        # 不管 cookie 是什麼語言，中英文都在（service worker 存下來後不會跟著切換）
        for lang in ("zh-Hant", "en"):
            self.client.set_cookie("lang", lang)
            html = self.page("/offline")
            self.assertIn("暫時連不上網站", html)
            self.assertIn("Can&#39;t reach the site", html)
            self.assertIn('lang="en"', html)
