"""多國語言的進度檢查：找出模板和 JS 裡還沒翻譯的中文。

列出兩種問題：
  1. 沒包起來的中文：模板裡沒用 _('...')、JS 裡沒用 t('...') 的中文（註解、JS 的 console.warn 等開發者訊息不算）
  2. 包了但沒翻譯：有用 _() / t() 包起來，translations/en.json 卻沒有這句
另外也檢查專案根目錄的 .py：用 t("...")、i18n.t("...")、i18n.translate("...") 包起來的句子有沒有翻譯。
（Python 裡的中文很多是註解、記錄錯誤用的訊息，不一定要翻，所以 .py 只檢查第 2 種。）

執行（在專案根目錄）：
    python tools/i18n_check.py                       # 檢查 templates/*.html 和 static/*.js 全部
    python tools/i18n_check.py base.html home.html   # 只檢查這幾個檔案（寫檔名就好）
    python tools/i18n_check.py utils.py              # .py 也可以指定

全部沒問題時結束碼是 0，有問題是 1（之後想放進自動檢查可以用）。
"""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = ROOT / "templates"
STATIC_DIR = ROOT / "static"
EN_FILE = ROOT / "translations" / "en.json"

# 中文字（CJK 統一表意文字）。正規表示式（regex）：用來描述「要找的文字長什麼樣子」的寫法
CJK = re.compile(r"[\u4e00-\u9fff]")

# 故意不翻譯的文字：兩種語言的人都看得懂，或是語言名稱本身
IGNORE_TEXT = ["語言 Language", "繁體中文"]
# JS 裡只有開發者會看到的訊息（印在瀏覽器的主控台、或丟出錯誤給 catch 接住），不用翻譯
DEV_ONLY_JS = re.compile(r"console\.(log|warn|error|info)\(|new Error\(")
# 拿字串做比較（例如 select.value !== "營業時間"）：比的是資料庫存的值，是給程式判斷的，不是畫面上的字
COMPARISON = re.compile(r"[!=]==?\s*(['\"])[^'\"]*\1")
# 故意中英並列、不用 _() 的檔案：離線頁會在 service worker 安裝時存進手機，之後不會跟著語言切換
BILINGUAL_FILES = {"offline.html"}

# 被翻譯函式包起來的字串：模板用 _('...')，JS 用 t('...')；單引號、雙引號都可以
# \b：「單字邊界」，避免把 split('...') 的 t( 也算進來
TEMPLATE_CALL = re.compile(r"\b_\(\s*(['\"])(.*?)(?<!\\)\1")
JS_CALL = re.compile(r"\bt\(\s*(['\"])(.*?)(?<!\\)\1")

# 註解：模板的 {# #}、HTML 的 <!-- -->；JS 的 /* */ 和 //
TEMPLATE_COMMENTS = re.compile(r"\{#.*?#\}|<!--.*?-->", re.S)
JS_COMMENTS = re.compile(r"/\*.*?\*/|(?<![:\\])//[^\n]*", re.S)


def blank_out(match):
    """把註解換成空白，但保留換行，這樣後面算出來的行號才不會跑掉。"""
    return re.sub(r"[^\n]", " ", match.group(0))


def check_file(path, translations):
    """檢查一個檔案，回傳 (沒包起來的行, 包了但沒翻譯的字串)。

    沒包起來的行：[(行號, 那一行的內容), ...]
    沒翻譯的字串：[(行號, 中文字串), ...]
    """
    if path.name in BILINGUAL_FILES:
        return [], []
    is_js = path.suffix == ".js"
    comments = JS_COMMENTS if is_js else TEMPLATE_COMMENTS
    call = JS_CALL if is_js else TEMPLATE_CALL

    text = comments.sub(blank_out, path.read_text(encoding="utf-8"))
    unwrapped, untranslated = [], []
    for number, line in enumerate(text.splitlines(), start=1):
        # 先找出包起來的字串，檢查 en.json 有沒有翻譯
        for match in call.finditer(line):
            source = match.group(2)
            if CJK.search(source) and source not in translations:
                untranslated.append((number, source))
        # 再把包起來的部分和故意不翻的文字拿掉，剩下還有中文就是「沒包起來」
        if is_js and DEV_ONLY_JS.search(line):
            continue
        rest = COMPARISON.sub("", call.sub("", line))
        for word in IGNORE_TEXT:
            rest = rest.replace(word, "")
        if CJK.search(rest):
            unwrapped.append((number, line.strip()))
    return unwrapped, untranslated


def check_python(path, translations):
    """檢查一個 .py：找出 t("中文")、i18n.translate("中文", ...) 這種呼叫，回傳 en.json 沒有的 [(行號, 中文), ...]。

    用 ast（Python 內建的「把程式碼拆成結構」的工具）找函式呼叫，比用正規表示式準：
    註解和說明文字裡的範例不會被算進來。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    missing = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        first = node.args[0]
        if (name in ("t", "translate") and isinstance(first, ast.Constant) and isinstance(first.value, str)
                and CJK.search(first.value) and first.value not in translations):
            missing.append((node.lineno, first.value))
    return missing


def python_files(names):
    """要檢查的 .py：專案根目錄的 .py（i18n.py 本身只有說明用的範例，不算）；names 有給就只挑那幾個。"""
    every = sorted(p for p in ROOT.glob("*.py") if p.name != "i18n.py")
    return [p for p in every if p.name in names] if names else every


def target_files(names):
    """要檢查的檔案；names 是空的就是 templates/*.html 和 static/*.js 全部。"""
    every = sorted(TEMPLATE_DIR.glob("*.html")) + sorted(STATIC_DIR.glob("*.js"))
    if not names:
        return every
    picked = [p for p in every if p.name in names]
    missing = set(names) - {p.name for p in picked} - {p.name for p in python_files(names)}
    if missing:
        print("找不到這些檔案（只寫檔名，例如 base.html）：" + "、".join(sorted(missing)))
    return picked


def main(names):
    with open(EN_FILE, encoding="utf-8") as f:
        translations = json.load(f)

    files = target_files(names)
    total_unwrapped = total_untranslated = 0
    for path in files:
        unwrapped, untranslated = check_file(path, translations)
        if not unwrapped and not untranslated:
            continue
        print(f"\n== {path.relative_to(ROOT).as_posix()} ==")
        for number, line in unwrapped:
            print(f"  第 {number} 行 沒包起來：{line[:80]}")
        for number, source in untranslated:
            print(f"  第 {number} 行 en.json 沒翻譯：{source}")
        total_unwrapped += len(unwrapped)
        total_untranslated += len(untranslated)

    py_files = python_files(names)
    for path in py_files:
        untranslated = check_python(path, translations)
        if untranslated:
            print(f"\n== {path.relative_to(ROOT).as_posix()} ==")
            for number, source in untranslated:
                print(f"  第 {number} 行 en.json 沒翻譯：{source}")
            total_untranslated += len(untranslated)

    print(f"\n檢查了 {len(files) + len(py_files)} 個檔案：沒包起來 {total_unwrapped} 行、沒翻譯 {total_untranslated} 句")
    return 0 if total_unwrapped == total_untranslated == 0 else 1


if __name__ == "__main__":
    # Windows 的終端機預設不是 UTF-8，印中文可能變亂碼或出錯，這裡統一改成 UTF-8
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
