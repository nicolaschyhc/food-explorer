"""檢查營業時間讀不讀得到（用完可以刪掉，不要 commit）"""
import utils

df = utils.load_restaurants()
print("資料來源：", utils.data_source(), "（sheet = Google 試算表，local = 範例資料）")
print("共", len(df), "間店")
print("欄位：", list(df.columns))

bad = []
for _, shop in df.iterrows():
    if utils.is_open_now(shop) is None:   # None = 判斷不出營業中還是休息中
        bad.append((shop["shop_id"], shop["name"], shop.get("hours")))

print("判斷不出營業狀態的店：", len(bad), "間")
for shop_id, name, hours in bad[:30]:
    print(f"  {shop_id} {name}：hours = {hours!r}")