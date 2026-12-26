"""檢查 Google 試算表裡的店家：哪些已經歇業、搬家，或在 Google 上找不到。

這個工具只會「列出清單」給人看，不會改試算表。要不要刪店、改資料，由組員看過清單後自己決定
（Google 的判斷偶爾會錯，例如 place_id 指到同名的別家分店）。

用法（在專案根目錄，也就是 app.py 所在的資料夾執行）：
    python tools/check_shop_status.py --limit 10    先試 10 間，確認額度和結果
    python tools/check_shop_status.py               檢查全部（會先告訴你要呼叫 Google 幾次、問你要不要繼續）
    python tools/check_shop_status.py --yes         不問，直接開始
    python tools/check_shop_status.py --restart     刪掉上次的結果，從頭重查
    python tools/check_shop_status.py --include-campus
                                                    校內學餐（清大校內、交大光復校區）也要用店名去 Google 找
                                                    （預設跳過：學餐大多不在 Google 上，沒有 place_id 是正常的）

需要的設定（跟網站一樣，放在 .env 或 .streamlit/secrets.toml）：
    SPREADSHEET_URL          店家資料的 Google 試算表
    GOOGLE_PLACES_API_KEY    Google Places API 金鑰（每查一間店就用一次額度）

怎麼檢查：
    1. 有 place_id 的店：向 Google 查它現在的營業狀態和位置
         - 永久歇業、暫時歇業 → 直接標出來
         - Google 上的位置離試算表的座標超過 MOVED_DISTANCE_M 公尺 → 「疑似搬家」
         - Google 說這個 place_id 不存在 → 「place_id 失效」
    2. 沒有 place_id 的店（預設只查校外的）：用「店名 + 地址」去 Google 搜尋
         - 找到名字相近、就在附近的店 → 「找到了」，附上建議的 place_id，可以貼回試算表
         - 找到同名的店，但離很遠 → 「疑似搬家」
         - 找不到，或找到的是別家店 → 「找不到」，要人工確認（可能倒了，也可能只是店名寫法不同）

結果存在專案根目錄的 shop_status_check.csv（Excel 打得開）。
    - 每查完一間就寫進檔案。網路斷掉、程式被關掉也沒關係，再執行一次會從斷掉的地方接著查，
      已經查過的店不會再查（不會重複用額度）。
    - ⚠️ Google 規定：除了 place_id，從 Google 查到的資料（店名、地址等）不能長期保存。
      這個檔案看完、處理完就刪掉，也不要 commit（已經寫在 .gitignore 裡）。
"""
import sys
from pathlib import Path

# 新觀念：python 執行 tools/check_shop_status.py 時，只會在 tools/ 資料夾裡找 import 的檔案。
# 把上一層（專案根目錄）加進搜尋路徑，才 import 得到 config.py、utils.py。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse  # noqa: E402（noqa：告訴檢查工具「import 不在檔案最上面是故意的」）
import csv  # noqa: E402
import difflib  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import time  # noqa: E402

import requests  # noqa: E402

import config  # noqa: E402
import utils  # noqa: E402

# ---------- 設定值（想調整就改這裡） ----------
MOVED_DISTANCE_M = 300     # Google 的位置離試算表座標超過幾公尺，就標成「疑似搬家」
FOUND_DISTANCE_M = 150     # 用店名搜尋時，離試算表座標幾公尺內才算「找到同一間」
SEARCH_RADIUS_M = 2000     # 用店名搜尋時，優先找試算表座標附近多大範圍內的店
NAME_SIMILARITY = 0.6      # 店名相似度（0～1）超過這個值，才算是同一間店的名字
REQUEST_TIMEOUT = 8        # 每次連線最多等幾秒（等太久通常是網路不穩，不如重試）
MAX_RETRIES = 3            # 連線失敗時最多試幾次
PAUSE_SECONDS = 0.2        # 每查完一間停一下，不要一次送太多請求給 Google

# 沒有 place_id 也正常的區域（學餐），預設不用店名去搜尋
CAMPUS_AREAS = {"清大校內", "交大光復校區"}
# 試算表沒有座標時，用清大小吃部當作搜尋的中心點
DEFAULT_CENTER = (24.79317115, 120.9931954)

OUTPUT_FILE = Path(__file__).resolve().parent.parent / "shop_status_check.csv"
FIELDS = ["shop_id", "name", "結果", "原因", "距離_m", "建議place_id"]

DETAILS_URL = "https://places.googleapis.com/v1/places/{place_id}"
SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
# 只要這幾個欄位（欄位越多，Google 收費的等級可能越高）
DETAILS_FIELDS = "id,displayName,location,businessStatus"
SEARCH_FIELDS = "places.id,places.displayName,places.location,places.businessStatus"

# 「查詢失敗」的店下次執行會重查；其他結果都算查過了
FAILED = "查詢失敗"


# ---------- 計算用的小函式（不連網路，tests/ 裡有測試） ----------
def distance_m(lat1, lon1, lat2, lon2):
    """兩個座標之間的直線距離（公尺）。

    新觀念：地球是圓的，不能直接拿經緯度相減，這裡用的是 haversine 公式。
    """
    r = 6371000  # 地球半徑（公尺）
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def simplify(name):
    """比對店名前先整理：去掉括號裡的分店名、空白和標點，英文轉小寫，去掉結尾的「店」。

    例：「CoCo都可（東南街）」→「coco都可」、「轉角早餐店」→「轉角早餐」
    """
    name = re.sub(r"[（(].*?[）)]", "", str(name))
    name = re.sub(r"[\s・·．.\-｜|、,，/]", "", name).lower()
    return re.sub(r"店$", "", name)


def names_match(ours, google):
    """我們的店名和 Google 的店名像不像同一間店。

    一個包含另一個就算（「金品」和「金品魷魚羹臭豆腐」）；
    不然看相似度（「唐老鴨燒腊店」和「唐老鴨燒臘店」只差一個字）。
    """
    a, b = simplify(ours), simplify(google)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    # 新觀念：difflib.SequenceMatcher 會算兩個字串有多像，1 = 完全一樣、0 = 完全不同
    return difflib.SequenceMatcher(None, a, b).ratio() >= NAME_SIMILARITY


def shop_position(shop):
    """試算表裡這間店的座標 (lat, lon)；沒填座標回傳 None。"""
    try:
        lat, lon = float(shop.get("lat")), float(shop.get("lon"))
    except (TypeError, ValueError):
        return None
    if math.isnan(lat) or math.isnan(lon):   # 空白格讀進來是 NaN（not a number）
        return None
    return lat, lon


def place_id_of(shop):
    """試算表裡的 place_id（去掉空白）；沒填回傳空字串。"""
    value = shop.get("place_id")
    return value.strip() if isinstance(value, str) else ""


def needs_check(shop, include_campus=False):
    """這間店要不要查。有 place_id 的一定查；沒有的話，校內學餐預設跳過。"""
    if place_id_of(shop):
        return True
    return include_campus or shop.get("area") not in CAMPUS_AREAS


def _google_name(place):
    return place.get("displayName", {}).get("text", "")


def _google_distance(place, shop):
    """Google 上的位置離試算表座標幾公尺（整數）；任一邊沒有座標回傳 None。"""
    ours = shop_position(shop)
    loc = place.get("location") or {}
    if ours is None or "latitude" not in loc:
        return None
    return round(distance_m(ours[0], ours[1], loc["latitude"], loc["longitude"]))


def _closed_result(place):
    """Google 說歇業的話，回傳 (結果, 原因)；沒歇業回傳 None。"""
    status = place.get("businessStatus", "")
    if status == "CLOSED_PERMANENTLY":
        return "永久歇業", "Google 顯示永久歇業"
    if status == "CLOSED_TEMPORARILY":
        return "暫時歇業", "Google 顯示暫時歇業（之後可能重新營業）"
    return None


def classify_details(place, shop):
    """有 place_id 的店：依 Google 查到的資料判斷結果。

    place：Google 回傳的店家資料（dict）；None 代表 Google 說這個 place_id 不存在。
    回傳 dict：結果、原因、距離_m、建議place_id。
    """
    if place is None:
        return {"結果": "place_id 失效", "原因": "Google 找不到這個 place_id，可能要重新查",
                "距離_m": "", "建議place_id": ""}
    dist = _google_distance(place, shop)
    row = {"距離_m": "" if dist is None else dist, "建議place_id": ""}
    closed = _closed_result(place)
    if closed:
        row["結果"], row["原因"] = closed
    elif dist is not None and dist > MOVED_DISTANCE_M:
        row["結果"] = "疑似搬家"
        row["原因"] = f"Google 上的位置離試算表座標 {dist} 公尺（也可能是當初座標標錯）"
    else:
        row["結果"], row["原因"] = "正常", ""
    return row


def classify_search(place, shop):
    """沒有 place_id 的店：依「用店名搜尋」找到的第一間店判斷結果。

    place：Google 搜尋到的第一間店（dict）；None 代表什麼都沒找到。
    """
    if place is None:
        return {"結果": "找不到", "原因": "Google 用店名找不到任何店，要人工確認",
                "距離_m": "", "建議place_id": ""}
    g_name = _google_name(place)
    dist = _google_distance(place, shop)
    row = {"距離_m": "" if dist is None else dist, "建議place_id": ""}

    if not names_match(shop.get("name", ""), g_name):
        row["結果"] = "找不到"
        row["原因"] = f"Google 找到的是「{g_name}」，不像同一間店，要人工確認"
        return row

    closed = _closed_result(place)
    if closed:
        row["結果"], row["原因"] = closed
    elif dist is not None and dist > MOVED_DISTANCE_M:
        row["結果"] = "疑似搬家"
        row["原因"] = f"同名的店在 {dist} 公尺外（「{g_name}」），可能搬走了，也可能是別家分店"
    elif dist is None or dist <= FOUND_DISTANCE_M:
        row["結果"] = "找到了"
        row["原因"] = f"Google 上的「{g_name}」，可以把建議的 place_id 貼回試算表"
        row["建議place_id"] = place.get("id", "")
    else:
        # 在 FOUND_DISTANCE_M 和 MOVED_DISTANCE_M 之間：有點遠，不確定是不是同一間
        row["結果"] = "找不到"
        row["原因"] = f"找到「{g_name}」，但離試算表座標 {dist} 公尺，不確定是不是同一間，要人工確認"
    return row


def load_done(path):
    """讀上次的結果，回傳已經查過的 shop_id（字串）集合；「查詢失敗」的不算，下次會重查。"""
    if not Path(path).exists():
        return set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {row["shop_id"] for row in csv.DictReader(f) if row.get("結果") != FAILED}


def remove_failed_rows(path):
    """把上次「查詢失敗」的列刪掉（這次會重查，避免同一間店出現兩列）。"""
    if not Path(path).exists():
        return
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [row for row in csv.DictReader(f) if row.get("結果") != FAILED]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def append_row(path, row):
    """把一間店的結果接在檔案最後面（檔案不存在就先寫標題列）。

    utf-8-sig：讓 Windows 的 Excel 打開不會亂碼（只在檔案開頭寫一次記號）。
    """
    is_new = not Path(path).exists()
    with open(path, "a", encoding="utf-8-sig" if is_new else "utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if is_new:
            writer.writeheader()
        writer.writerow(row)


# ---------- 連 Google 的函式 ----------
class LookupFailed(Exception):
    """試了 MAX_RETRIES 次都連不上 Google。"""


def _request(method, url, **kwargs):
    """送出請求；連線失敗就等一下再試，最多試 MAX_RETRIES 次。

    回傳 requests 的回應物件；全部失敗就丟出 LookupFailed。
    """
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.request(method, url, timeout=REQUEST_TIMEOUT, **kwargs)
            if resp.status_code in (400, 404):   # 400、404：Google 說 place_id 不存在，重試也沒用
                return resp
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            last_error = e
            print(f"   連線失敗（第 {attempt} 次）：{type(e).__name__}", flush=True)
            time.sleep(2 * attempt)   # 第 1 次失敗等 2 秒、第 2 次等 4 秒……
    raise LookupFailed(str(last_error))


def get_details(place_id, api_key):
    """用 place_id 查店家資料；Google 說不存在回傳 None。"""
    resp = _request("GET", DETAILS_URL.format(place_id=place_id),
                    headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": DETAILS_FIELDS})
    if resp.status_code in (400, 404):
        return None
    return resp.json()


def search_by_name(shop, api_key):
    """用「店名 + 地址」搜尋，回傳找到的第一間店；什麼都沒找到回傳 None。"""
    address = shop.get("address")
    hint = address if isinstance(address, str) and address.strip() else "新竹市東區"
    lat, lon = shop_position(shop) or DEFAULT_CENTER
    body = {
        "textQuery": f"{shop.get('name', '')} {hint}",
        "languageCode": "zh-TW",
        "pageSize": 1,
        # locationBias：優先找這個範圍內的店（範圍外的也可能被找到，所以後面還要算距離）
        "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lon},
                                    "radius": float(SEARCH_RADIUS_M)}},
    }
    resp = _request("POST", SEARCH_URL, json=body,
                    headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": SEARCH_FIELDS})
    places = resp.json().get("places", [])
    return places[0] if places else None


def check_shop(shop, api_key):
    """檢查一間店，回傳要寫進 CSV 的一列（dict）。"""
    row = {"shop_id": shop.get("shop_id"), "name": shop.get("name", "")}
    try:
        pid = place_id_of(shop)
        if pid:
            row.update(classify_details(get_details(pid, api_key), shop))
        else:
            row.update(classify_search(search_by_name(shop, api_key), shop))
    except LookupFailed:
        row.update({"結果": FAILED, "原因": "連不上 Google（網路不穩），再執行一次會重查",
                    "距離_m": "", "建議place_id": ""})
    return row


# ---------- 主程式 ----------
def parse_args(argv):
    parser = argparse.ArgumentParser(description="檢查試算表裡的店家有沒有歇業、搬家")
    parser.add_argument("--limit", type=int, help="這次最多查幾間（先試少量）")
    parser.add_argument("--yes", action="store_true", help="不要問，直接開始")
    parser.add_argument("--restart", action="store_true", help="刪掉上次的結果，從頭重查")
    parser.add_argument("--include-campus", action="store_true", help="校內學餐也用店名去 Google 找")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)

    api_key = config.places_api_key()
    if not api_key:
        print("找不到 GOOGLE_PLACES_API_KEY，請先在 .env 或 .streamlit/secrets.toml 設定金鑰")
        return 1

    df = utils.load_restaurants()
    if utils.data_source() != "sheet":
        # 沒讀到試算表（例如沒設網址、網路斷線），用到的是備用資料，檢查結果沒有意義
        print(f"沒有讀到 Google 試算表（資料來源：{utils.data_source()}），請檢查 SPREADSHEET_URL 和網路")
        return 1

    if args.restart and OUTPUT_FILE.exists():
        OUTPUT_FILE.unlink()   # unlink = 刪除檔案
    remove_failed_rows(OUTPUT_FILE)
    done = load_done(OUTPUT_FILE)

    # 新觀念：to_dict("records") 把表格變成一列一個 dict 的清單，方便一間一間處理
    shops = [s for s in df.to_dict("records") if needs_check(s, args.include_campus)]
    todo = [s for s in shops if str(s.get("shop_id")) not in done]
    already = len(shops) - len(todo)
    if args.limit is not None:
        todo = todo[:args.limit]

    print(f"試算表共 {len(df)} 間店，要檢查 {len(shops)} 間（上次已查過 {already} 間）")
    if not todo:
        print(f"沒有要查的店。結果在 {OUTPUT_FILE.name}；想從頭重查請加 --restart")
        return 0
    print(f"這次會查 {len(todo)} 間，大約呼叫 Google {len(todo)} 次（每次都會用到 Places API 額度）")
    if not args.yes:
        try:
            answer = input("要繼續嗎？(y/n) ").strip().lower()
        except EOFError:   # 沒有鍵盤可以輸入（例如被別的程式呼叫）就當作不要
            answer = ""
        if answer != "y":
            print("已取消，沒有呼叫 Google")
            return 0

    counts = {}
    for i, shop in enumerate(todo, start=1):
        row = check_shop(shop, api_key)
        append_row(OUTPUT_FILE, row)
        counts[row["結果"]] = counts.get(row["結果"], 0) + 1
        # 正常的店不用印原因；有問題的才印，邊跑邊能看到
        note = "" if row["結果"] == "正常" else f"：{row['原因']}"
        print(f"[{i}/{len(todo)}] {row['shop_id']} {row['name']} → {row['結果']}{note}", flush=True)
        time.sleep(PAUSE_SECONDS)

    print("\n這次的結果：", "、".join(f"{k} {v} 間" for k, v in counts.items()))
    print(f"完整清單在 {OUTPUT_FILE.name}（用 Excel 打開，依「結果」欄篩選）")
    if counts.get(FAILED):
        print(f"有 {counts[FAILED]} 間連不上 Google，再執行一次同樣的指令會只重查這些")
    print("提醒：這個工具不會改試算表；處理完請刪掉 CSV（Google 規定查到的資料不能長期保存）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
