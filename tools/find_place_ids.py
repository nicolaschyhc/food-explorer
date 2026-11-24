"""一次性工具：用店名、地址和座標到 Google 找每間店的 place_id。

用法（Windows PowerShell）：
  1. 在 Google Sheet 選「檔案 > 下載 > 逗號分隔值 (.csv)」，存成 restaurants.csv
  2. $env:GOOGLE_PLACES_API_KEY="你的金鑰"
  3. python tools/find_place_ids.py restaurants.csv
  4. 打開產生的 place_id_check.csv：
     - status 是「OK」的，Google 找到的店就在表單座標附近，通常可以直接用
     - status 是「請確認」的，距離太遠或店名對不上，要人工看 google_name、google_address
  5. 只把 place_id 貼回 Google Sheet 的 place_id 欄
  6. 刪掉 place_id_check.csv，不要 commit 到 GitHub
     （Google 規定除了 place_id，其他資料不能長期保存）

為了節省額度，預設會跳過兩種店：
  - 表單裡已經有 place_id 的店
  - place_id_check.csv 裡已經有的店（之前跑過、結果還沒處理完的）
新結果會接在 place_id_check.csv 後面，舊的結果會保留。
想全部重查就先刪掉 place_id_check.csv，再加 --all：
  python tools/find_place_ids.py restaurants.csv --all
"""
import csv
import math
import os
import re
import sys

import requests

CHECK_FILE = "place_id_check.csv"
SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"

# 表單裡「小吃部」的座標，當作清大的中心點；店沒有座標時用這個
NTHU_CENTER = {"latitude": 24.79317115, "longitude": 120.9931954}
SEARCH_RADIUS_M = 2000.0

# 店有座標時，只在座標附近找，比較不會找到別間分店
NEAR_RADIUS_M = 200.0
# Google 找到的店離表單座標超過這個距離，就標成「請確認」
OK_DISTANCE_M = 150.0

# 沒有地址時，依 area 決定搜尋時要加上的地名
AREA_HINT = {
    "清大校內": "清華大學",
    "交大光復校區": "陽明交通大學 光復校區",
    "校外": "新竹市東區",
}


def to_float(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def distance_m(lat1, lon1, lat2, lon2):
    """兩個座標之間的距離（公尺）。"""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def simplify(name):
    """去掉括號裡的分店名和空白，用來比對店名。"""
    name = re.sub(r"[（(].*?[）)]", "", name)
    return re.sub(r"\s+", "", name).lower()


def name_matches(ours, google):
    a, b = simplify(ours), simplify(google)
    if not a or not b:
        return False
    return a in b or b in a


def search_place(name, address, api_key, area="", building="", lat=None, lon=None):
    """回傳 Google 找到的第一間店（dict），找不到就回傳 None。"""
    if address:
        query = f"{name} {address}"
    else:
        query = f"{name} {AREA_HINT.get(area, '新竹')} {building}".strip()

    if lat is not None and lon is not None:
        circle = {"center": {"latitude": lat, "longitude": lon}, "radius": NEAR_RADIUS_M}
    else:
        circle = {"center": NTHU_CENTER, "radius": SEARCH_RADIUS_M}

    body = {
        "textQuery": query,
        "languageCode": "zh-TW",
        "pageSize": 1,
        "locationBias": {"circle": circle},
    }
    headers = {
        "X-Goog-Api-Key": api_key,
        # 店名、地址、座標只用來讓你確認有沒有找錯店，不會存進表單
        "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress,places.location",
    }
    resp = requests.post(SEARCH_URL, json=body, headers=headers, timeout=10)
    resp.raise_for_status()

    places = resp.json().get("places", [])
    return places[0] if places else None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    search_all = "--all" in sys.argv
    if len(args) != 1:
        print("用法：python tools/find_place_ids.py restaurants.csv [--all]")
        sys.exit(1)

    api_key = os.environ.get("GOOGLE_PLACES_API_KEY")
    if not api_key:
        print("找不到環境變數 GOOGLE_PLACES_API_KEY，請先設定金鑰")
        sys.exit(1)

    with open(args[0], encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    # 之前跑過的結果，裡面有的店這次不再查
    old_results = []
    if os.path.exists(CHECK_FILE):
        with open(CHECK_FILE, encoding="utf-8-sig", newline="") as f:
            old_results = list(csv.DictReader(f))
    done_ids = {r["shop_id"] for r in old_results}

    if not search_all:
        rows = [r for r in rows if not (r.get("place_id") or "").strip()]
    skipped = [r for r in rows if r["shop_id"] in done_ids]
    rows = [r for r in rows if r["shop_id"] not in done_ids]
    if skipped:
        print(f"{CHECK_FILE} 裡已經有 {len(skipped)} 間的結果，這次跳過")
    print(f"要查 {len(rows)} 間店\n")

    results = []
    for row in rows:
        name = row["name"].strip()
        lat = to_float(row.get("lat"))
        lon = to_float(row.get("lon"))
        try:
            place = search_place(
                name, (row.get("address") or "").strip(), api_key,
                area=(row.get("area") or "").strip(),
                building=(row.get("building") or "").strip(),
                lat=lat, lon=lon,
            )
        except requests.RequestException as e:
            print(f"[錯誤] {name}：{e}")
            place = None

        if place is None:
            place_id, g_name, g_address, dist = "", "", "", ""
            status = "找不到"
        else:
            place_id = place["id"]
            g_name = place.get("displayName", {}).get("text", "")
            g_address = place.get("formattedAddress", "")
            loc = place.get("location", {})
            if lat is not None and lon is not None and loc:
                dist = round(distance_m(lat, lon, loc["latitude"], loc["longitude"]))
            else:
                dist = ""
            close = dist != "" and dist <= OK_DISTANCE_M
            status = "OK" if close and name_matches(name, g_name) else "請確認"

        print(f"{row['shop_id']:>3} [{status}] {name} -> {g_name} {dist}")
        results.append({
            "shop_id": row["shop_id"],
            "name": name,
            "status": status,
            "place_id": place_id,
            "google_name": g_name,
            "google_address": g_address,
            "distance_m": dist,
        })

    if not results:
        print("沒有需要查的店")
        return

    # 舊結果在前、新結果接在後面；舊檔沒有的欄位留空
    fieldnames = list(results[0].keys())
    all_results = [{k: r.get(k, "") for k in fieldnames} for r in old_results] + results

    # utf-8-sig 讓 Windows 的 Excel 打開不會亂碼
    with open(CHECK_FILE, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_results)

    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(f"\n完成，這次查了 {len(results)} 間，結果接在 {CHECK_FILE} 後面：", counts)


if __name__ == "__main__":
    main()
