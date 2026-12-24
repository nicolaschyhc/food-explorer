"""多國語言（繁中／英文）的翻譯工具，不含畫面。

做法：用「中文原文」當鑰匙查翻譯字典（translations/en.json）。
    {"找店家": "Explore", "{n} 間店": "{n} places"}
- 找不到翻譯就顯示中文原文，所以還沒翻到的頁面照常顯示中文，不會壞掉。
- 有變數的句子用 {n} 這種「佔位符」：t("{n} 間店", n=3) → 中文「3 間店」、英文「3 places」。
- 繁體中文是預設語言，不需要翻譯檔（字典是空的，直接顯示原文）。

使用者選的語言存在 cookie「lang」裡（cookie：瀏覽器幫網站記住的一小段文字，每次開網頁都會一起送來）。
詳細計畫見 docs/i18n-plan.md。
"""
import json
from pathlib import Path

from flask import has_request_context, request
from markupsafe import escape   # Flask 內建的套件：把文字裡的 < > 等符號轉成安全的寫法

SUPPORTED = ("zh-Hant", "en")   # 支援的語言代碼；之後要加語言，在這裡加一個代碼＋一個翻譯檔
DEFAULT = "zh-Hant"             # 預設一律繁中，不看瀏覽器的語言設定
COOKIE_NAME = "lang"
LANG_NAMES = {"zh-Hant": "繁體中文", "en": "English"}   # 語言名稱本身不翻譯，切換選單顯示用

TRANSLATION_DIR = Path(__file__).resolve().parent / "translations"


def load_translations(folder=TRANSLATION_DIR):
    """讀 translations/ 裡的每個 .json，回傳 {"en": {中文: 英文, ...}}。

    檔名（不含 .json）就是語言代碼，例如 en.json → "en"。
    """
    result = {}
    for path in sorted(Path(folder).glob("*.json")):
        with open(path, encoding="utf-8") as f:
            result[path.stem] = json.load(f)
    return result


# 啟動網站時讀一次就好，不用每開一頁都讀檔案（改了翻譯檔要重新啟動 python app.py）
TRANSLATIONS = load_translations()


def translate(text, lang, /, **kwargs):
    """把中文 text 翻成 lang 語言；找不到翻譯就回傳中文原文。

    有 kwargs 時，把 {名稱} 換成對應的值，例如 translate("{n} 間店", "en", n=3) → "3 places"。
    翻譯檔裡有分單複數的句子，n=1 時用 "one" 那句（"1 place"），其他用 "other"。
    參數列表裡的「/」：它前面的 text、lang 只能照位置傳，不能寫成 text=...。
    這樣佔位符就算取名叫 {text}、{lang}，也不會跟這兩個參數撞名。
    """
    # 同一個中文在不同地方意思不同時（例如「評分」：導覽列是 Reviews、表單欄位是 Rating），
    # 鑰匙可以寫成「評分|表單欄位」：翻譯檔用整串查；查不到（例如中文模式）就只顯示「|」前面的字
    default = text.split("|", 1)[0]
    result = TRANSLATIONS.get(lang, {}).get(text, default)
    # 單複數：英文「1 review」「2 reviews」不一樣，翻譯檔可以寫成 {"one": "...", "other": "..."}，
    # 依佔位符 n 是不是 1 挑一句（中文不分單複數，不用寫）
    if isinstance(result, dict):
        result = result["one"] if kwargs.get("n") in (1, "1") else result["other"]
    if not kwargs:
        return result
    # 要把 HTML 元素放進句子時（例如預算那句的 <output>），模板會傳 Markup（Jinja 標成「安全的 HTML」的字串）。
    # 這時句子本身也要轉成 Markup，format 才會保留那段 HTML、同時把其他一般的值跳脫（避免被塞進奇怪的 HTML）。
    has_html = any(hasattr(value, "__html__") for value in kwargs.values())
    try:
        return escape(result).format(**kwargs) if has_html else result.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        # 翻譯檔打錯（例如佔位符名稱不一樣、少了大括號）時，退回中文原文，網頁不會因此出錯
        try:
            return escape(default).format(**kwargs) if has_html else default.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return default


def normalize_lang(value):
    """只接受 SUPPORTED 裡的語言代碼，其他值（空的、亂填的）一律當預設的繁中。"""
    return value if value in SUPPORTED else DEFAULT


def get_lang():
    """目前這個網頁請求要用的語言（從 cookie 讀）。

    不在網頁請求裡呼叫時（例如跑測試、工具腳本），沒有 cookie 可讀，回傳預設的繁中。
    """
    if not has_request_context():
        return DEFAULT
    return normalize_lang(request.cookies.get(COOKIE_NAME))


def t(text, /, **kwargs):
    """模板裡的 _()：用目前的語言翻譯 text。"""
    return translate(text, get_lang(), **kwargs)


def js_dict():
    """目前語言的整個翻譯字典，base.html 會放進 window.I18N 給 JS 用；繁中是空字典。"""
    return TRANSLATIONS.get(get_lang(), {})


def safe_next_url(value, default="/"):
    """切換語言後要導回的網址：只能是站內路徑，否則回傳 default。

    為什麼要檢查？如果什麼網址都接受，壞人可以做一個「/lang/en?next=https://假網站」的連結，
    看起來是我們的網站，點下去卻被帶到別的網站（這叫「開放重新導向」漏洞）。
    """
    if not value or not value.startswith("/"):
        return default
    # //evil.com 和 /\evil.com 會被瀏覽器當成「另一個網站」，要擋掉
    if value.startswith("//") or value.startswith("/\\"):
        return default
    # 換行等看不見的控制字元可能被拿來偽造 HTTP 標頭，一律不接受
    if any(ord(ch) < 32 for ch in value):
        return default
    return value
