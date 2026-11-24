"""從 OpenStreetMap 抓清大、交大附近的餐飲店，輸出成 CSV。

OpenStreetMap（OSM）是開放授權（ODbL）的地圖資料，可以合法存進自己的表單，
但 app 裡要標示「© OpenStreetMap contributors」。

用法（Windows PowerShell，在專案資料夾）：
  1. 先把 Google Sheet 下載成 restaurants.csv（檔案 > 下載 > CSV），放在專案資料夾
     （沒有這個檔也能跑，只是不會幫你比對現有店家）
  2. python tools/fetch_osm_places.py
  3. 打開產生的 osm_places.csv：
     - matched_shop_id 有值：OSM 上找到的店，可能就是表單裡的那間 → 可以拿它的 lat / lon 補座標
       match_distance_m 是跟表單裡那間店（沒座標時用校區位置）的距離，太遠多半是比對錯
     - matched_shop_id 空白：表單裡還沒有的店 → 挑想加的店再加進表單
  4. 名字比對是用「店名互相包含」判斷，可能比對錯，填進表單前請人工確認
"""
import csv
import math
import os
import re
import sys

import requests

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# 清大與交大光復校區中間的位置，半徑 2 公里可以涵蓋兩間學校和清大夜市
CENTER_LAT, CENTER_LON = 24.790, 120.995
RADIUS_M = 2000

# 要抓的店家類型：餐廳、速食、咖啡廳、美食街、冰品
AMENITIES = ["restaurant", "fast_food", "cafe", "food_court", "ice_cream"]

AMENITY_ZH = {
    "restaurant": "餐廳",
    "fast_food": "速食",
    "cafe": "咖啡廳",
    "food_court": "美食街",
    "ice_cream": "冰品",
}

# 表單裡沒有座標的店，用所在校區的大概位置來判斷是哪一間分店（只用在比對，不會寫進結果）
AREA_CENTER = {
    "清大校內": (24.7932, 120.9932),
    "交大光復校區": (24.7869, 120.9975),
}

OUTPUT_CSV = "osm_places.csv"
SHEET_CSV = "restaurants.csv"


def build_query():
    amenity_regex = "|".join(AMENITIES)
    return f"""
[out:json][timeout:60];
nwr["amenity"~"^({amenity_regex})$"](around:{RADIUS_M},{CENTER_LAT},{CENTER_LON});
out center tags;
"""


def fetch_osm():
    """向 Overpass API 查詢，回傳 OSM 的 elements 清單。"""
    resp = requests.post(
        OVERPASS_URL,
        data={"data": build_query()},
        # Overpass 要求使用者說明自己是誰，不然可能被拒絕
        headers={"User-Agent": "NTHU-EAT student project (food-explorer)"},
        timeout=90,
    )
    resp.raise_for_status()
    return resp.json().get("elements", [])


def element_to_row(el):
    """把一筆 OSM 資料轉成我們要的欄位；沒有店名的直接略過。"""
    tags = el.get("tags", {})
    name = tags.get("name:zh") or tags.get("name") or ""
    if not name:
        return None

    # node 有 lat/lon；way（建築物輪廓）和 relation 要用 center
    if "lat" in el:
        lat, lon = el["lat"], el["lon"]
    else:
        center = el.get("center", {})
        lat, lon = center.get("lat"), center.get("lon")
    if lat is None or lon is None:
        return None

    address = "".join(
        tags.get(k, "") for k in ("addr:city", "addr:district", "addr:street", "addr:housenumber")
    )
    if address and tags.get("addr:housenumber") and not address.endswith("號"):
        address += "號"

    return {
        "osm_id": f"{el['type']}/{el['id']}",
        "name": name,
        "type": AMENITY_ZH.get(tags.get("amenity", ""), tags.get("amenity", "")),
        "cuisine": tags.get("cuisine", ""),
        "lat": round(lat, 7),
        "lon": round(lon, 7),
        "address": address,
        "opening_hours": tags.get("opening_hours", ""),
        "distance_m": round(distance_m(lat, lon, CENTER_LAT, CENTER_LON)),
    }


def distance_m(lat1, lon1, lat2, lon2):
    """兩點的直線距離（公尺）。"""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def normalize(name):
    """比對用：去掉括號內容、空白、常見的「店」「分店」字樣，英文轉小寫。"""
    name = re.sub(r"[（(][^）)]*[）)]", "", str(name))
    name = re.sub(r"\s+", "", name).lower()
    name = re.sub(r"^(清大|交大)", "", name)
    name = re.sub(r"(新竹)?(清大|交大|清華|交通大學)?(店|分店|門市)$", "", name)
    return name


def load_sheet():
    if not os.path.exists(SHEET_CSV):
        print(f"找不到 {SHEET_CSV}，略過和表單的比對")
        return []
    with open(SHEET_CSV, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def shop_position(shop):
    """表單裡這間店的位置：有座標用座標，沒有就用校區的大概位置，都沒有回傳 None。"""
    try:
        return float(shop["lat"]), float(shop["lon"])
    except (KeyError, TypeError, ValueError):
        return AREA_CENTER.get(shop.get("area", ""))


def match_shop(osm_row, shops):
    """店名互相包含就算比對到。
    比對到多間時（例如清大、交大都有麥當勞），選離這筆 OSM 資料最近的那間。
    回傳 (店家, 距離公尺)；距離未知時為 None。"""
    key = normalize(osm_row["name"])
    if len(key) < 2:
        return None, None
    candidates = []
    for shop in shops:
        sk = normalize(shop.get("name", ""))
        if len(sk) >= 2 and (key in sk or sk in key):
            pos = shop_position(shop)
            dist = distance_m(osm_row["lat"], osm_row["lon"], *pos) if pos else None
            candidates.append((dist if dist is not None else float("inf"),
                               abs(len(sk) - len(key)), shop, dist))
    if not candidates:
        return None, None
    candidates.sort(key=lambda c: (c[0], c[1]))
    _, _, shop, dist = candidates[0]
    return shop, (round(dist) if dist is not None else None)


def main():
    print("向 OpenStreetMap 查詢中（可能要等 10～30 秒）…")
    try:
        elements = fetch_osm()
    except requests.RequestException as e:
        print(f"查詢失敗：{e}")
        print("Overpass 伺服器有時會忙碌，過幾分鐘再試一次")
        sys.exit(1)

    rows, seen = [], set()
    for el in elements:
        row = element_to_row(el)
        if row and row["osm_id"] not in seen:
            seen.add(row["osm_id"])
            rows.append(row)

    shops = load_sheet()
    matched = 0
    for row in rows:
        shop, dist = match_shop(row, shops)
        row["matched_shop_id"] = shop["shop_id"] if shop else ""
        row["matched_name"] = shop["name"] if shop else ""
        # 跟表單裡那間店（或其校區）的距離；太遠（例如 > 300 公尺）多半是比對錯
        row["match_distance_m"] = "" if dist is None else dist
        matched += bool(shop)

    # 比對到的排前面，其餘依距離排序
    rows.sort(key=lambda r: (r["matched_shop_id"] == "", r["distance_m"]))

    fields = ["matched_shop_id", "matched_name", "match_distance_m", "name", "type", "cuisine",
              "lat", "lon", "address", "opening_hours", "distance_m", "osm_id"]
    with open(OUTPUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    print(f"共找到 {len(rows)} 間有店名的店，其中 {matched} 間可能是表單裡已有的店")
    print(f"結果在 {OUTPUT_CSV}（資料來源：© OpenStreetMap contributors）")


if __name__ == "__main__":
    main()
