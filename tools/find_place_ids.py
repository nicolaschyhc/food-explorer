"""一次性工具：用店名和地址到 Google 找每間店的 place_id。

用法（Windows PowerShell）：
  1. 在 Google Sheet 選「檔案 > 下載 > 逗號分隔值 (.csv)」，存成 restaurants.csv
  2. $env:GOOGLE_PLACES_API_KEY="你的金鑰"
  3. python tools/find_place_ids.py restaurants.csv
  4. 打開產生的 place_id_check.csv，確認 google_name、google_address 跟表單是同一間店
  5. 只把 place_id 那一欄貼回 Google Sheet 的 place_id 欄
  6. 刪掉 place_id_check.csv，不要 commit 到 GitHub
     （Google 規定除了 place_id，其他資料不能長期保存）
"""
import csv
import os
import sys

import requests

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"

# 表單裡「小吃部」的座標，當作清大的中心點，讓 Google 優先找這附近的店
NTHU_CENTER = {"latitude": 24.79317115, "longitude": 120.9931954}
SEARCH_RADIUS_M = 2000.0


# 沒有地址時，依 area 決定搜尋時要加上的地名
AREA_HINT = {
    "清大校內": "清華大學",
    "交大光復校區": "陽明交通大學 光復校區",
    "校外": "新竹 清華大學 附近",
}


def search_place(name, address, api_key, area="", building=""):
    """回傳 (place_id, google_name, google_address)，找不到就回傳三個空字串。"""
    if address:
        query = f"{name} {address}"
    else:
        query = f"{name} {AREA_HINT.get(area, '新竹')} {building}".strip()
    body = {
        "textQuery": query,
        "languageCode": "zh-TW",
        "pageSize": 1,
        "locationBias": {
            "circle": {"center": NTHU_CENTER, "radius": SEARCH_RADIUS_M}
        },
    }
    headers = {
        "X-Goog-Api-Key": api_key,
        # 拿店名和地址是為了讓你人工確認有沒有找錯店
        "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress",
    }
    resp = requests.post(SEARCH_URL, json=body, headers=headers, timeout=10)
    resp.raise_for_status()

    places = resp.json().get("places", [])
    if not places:
        return "", "", ""
    place = places[0]
    return (
        place["id"],
        place.get("displayName", {}).get("text", ""),
        place.get("formattedAddress", ""),
    )


def main():
    if len(sys.argv) != 2:
        print("用法：python tools/find_place_ids.py restaurants.csv")
        sys.exit(1)

    api_key = os.environ.get("GOOGLE_PLACES_API_KEY")
    if not api_key:
        print("找不到環境變數 GOOGLE_PLACES_API_KEY，請先設定金鑰")
        sys.exit(1)

    with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    results = []
    for row in rows:
        name = row["name"].strip()
        address = row.get("address", "").strip()
        try:
            place_id, g_name, g_address = search_place(
                name, address, api_key,
                area=row.get("area", "").strip(),
                building=row.get("building", "").strip(),
            )
        except requests.RequestException as e:
            print(f"[錯誤] {name}：{e}")
            place_id, g_name, g_address = "", "", ""

        mark = "" if place_id else "  <-- 找不到，請手動處理"
        print(f"{row['shop_id']:>3} {name} -> {g_name}{mark}")
        results.append({
            "shop_id": row["shop_id"],
            "name": name,
            "place_id": place_id,
            "google_name": g_name,
            "google_address": g_address,
        })

    # utf-8-sig 讓 Windows 的 Excel 打開不會亂碼
    with open("place_id_check.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)
    print("\n完成，結果在 place_id_check.csv")


if __name__ == "__main__":
    main()
