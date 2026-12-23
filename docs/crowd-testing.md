# 人潮回報：本機測試步驟

第 1～9 節是階段 2（回報按鈕、即時標籤），第 10～12 節是階段 3（人少優先排序、熱門時段統計圖）。

照順序做一次，大約 20 分鐘。所有回報都存在你電腦上的 `data/reports.db`，不會影響正式站。

---

## 0. 準備

1. 啟動：`python app.py`，打開 http://127.0.0.1:5000/info?all=1
2. **模擬手機寬度**：按 F12 → `Ctrl + Shift + M` → 上方選 iPhone 或 Pixel。以下每一步都在手機寬度下做。
3. 先自動測試一次，確認程式本身沒問題：
   ```
   python -m unittest tests.test_crowd tests.test_crowd_routes -v
   ```

> ⚠️ 改了 `.env` 之後，要把 `python app.py` 關掉（Ctrl + C）再重新啟動，設定才會生效。

---

## 1. 回報按鈕

| 步驟 | 要確認 |
|---|---|
| 找一間「🟢 營業中」的店，按「普通」 | 顯示「感謝回報！要的話可以補填排隊時間。」，按下的那顆變深色，出現「排隊大約幾分鐘？」 |
| 填 `10`，按「補填」 | 顯示「感謝回報！」，輸入框消失 |
| 另一間店按「擠」，排隊分鐘不填直接按「補填」 | 顯示「沒填也沒關係，已經算回報完成了。」 |
| 填 `200` 或 `abc` 再補填 | 紅字「排隊分鐘數請填 0～120 的整數」 |
| 點進 `/shop/<店家代號>` | 店家頁也有同樣的三顆按鈕 |
| 按「✨ 幫我推薦」，在推薦結果的卡片上按一次 | 一樣可以回報（推薦卡片是後來才塞進頁面的，用來確認事件委派有效） |

## 2. 防濫用

| 步驟 | 要確認 |
|---|---|
| 重新整理，對**同一間店**再按一次 | 紅字「你在 20 分鐘內已經回報過這間店的人潮了…」 |
| 找一間「🔴 休息中」的店按任一顆 | 紅字「這間店目前沒營業」 |
| F12 → Network 分頁 → 把「No throttling」改成「Offline」，按任一顆 | 「目前離線，請連線後再送」。測完改回 No throttling |
| （選做）對 10 間不同的店各按一次，再按第 11 間 | 紅字「你這一小時已經送出 10 筆人潮回報了…」 |

---

## 3. 模擬多個裝置

伺服器靠瀏覽器 cookie 裡的隨機代碼分辨「裝置」（見 `app.py` 的 `report_context`），所以**換一個沒有 cookie 的瀏覽器 = 換一台裝置**。

| 方法 | 說明 |
|---|---|
| 一般視窗 + 無痕視窗 | 最簡單：一般視窗當裝置 A，無痕視窗（`Ctrl + Shift + N`）當裝置 B |
| 另一個瀏覽器 | Chrome 當 A、Edge 當 B、Firefox 當 C |
| 清 cookie | F12 → Application 分頁 → 左邊 Cookies → `http://127.0.0.1:5000` → 刪掉 `session`，重新整理後就是新裝置 |

注意：
- 同一個瀏覽器開好幾個無痕視窗，會**共用同一組 cookie**，算同一台裝置。要再一台新裝置，把無痕視窗全部關掉再開，或改用別的瀏覽器
- **測試時不要登入**。登入同一個帳號的話，換瀏覽器還是算同一個人（限頻也看帳號）

## 4. 即時標籤出現的條件

1. 挑一間營業中、還沒人回報的店（或先跑 `python tools/reviews_admin.py crowd-clear-demo`）
2. **裝置 A** 按「擠」，排隊補填 `10` → 重新整理：卡片上顯示「👥 尚無即時回報」（只有 1 個裝置）
3. **裝置 B**（無痕視窗）對同一間店按「擠」，排隊補填 `20` → 重新整理：
   - 出現紅色的「👥 人多」
   - 「排隊約 15 分鐘」（10 和 20 的中位數）
   - 「2 人回報 · 最近一筆 不到 1 分鐘前」
4. 裝置 A 也重新整理，應該看到一樣的標籤

> 送出回報時，伺服器會清掉那間店的快取，所以重新整理馬上看得到。
> 用工具指令（`crowd-demo`、`crowd-delete`）直接改資料庫時，網站不知道資料變了，最多要等 1 分鐘快取過期。

---

## 5. 測試不同時間的權重

權重 = 0.5 ^（經過分鐘數 ÷ 15），所以回報越舊影響越小。有三種方法可以測：

### 方法 A：跑現成的測試（最快）
```
python -m unittest tests.test_crowd.CrowdSummaryTest -v
```
`test_newer_reports_weigh_more`：A 剛剛說「擠」、B 30 分鐘前說「空」→ 加權平均 2.6，算「人多」；反過來是 1.4，算「人少」。

### 方法 B：直接把回報和時間傳進計算函式
`crowd_summary()` 可以傳 `now`，不用真的等時間過去。在專案資料夾執行：
```
python -c "
from datetime import timedelta
from report_service import crowd_summary
from time_utils import now_utc, utc_text
now = now_utc()
def r(level, minutes_ago, device):
    return {'level': level, 'wait_minutes': None, 'device_hash': device,
            'created_at': utc_text(now - timedelta(minutes=minutes_ago))}
print(crowd_summary([r(3, 0, 'A'), r(1, 30, 'B')], now))
print(crowd_summary([r(3, 0, 'A'), r(1, 30, 'B')], now + timedelta(minutes=20)))
"
```
第二行是「同樣的回報，20 分鐘後再看」：B 那筆已經超過 45 分鐘被排除，只剩 1 個裝置，所以變成「尚無即時回報」。

### 方法 C：暫時把資料庫裡的回報時間往前調
用網頁送出兩筆回報後，把最新那筆改成 30 分鐘前：
```
python -c "
import sqlite3
from datetime import timedelta
from time_utils import now_utc, utc_text
conn = sqlite3.connect('data/reports.db')
rid = conn.execute('SELECT MAX(id) FROM crowd_reports').fetchone()[0]
conn.execute('UPDATE crowd_reports SET created_at = ? WHERE id = ?', (utc_text(now_utc() - timedelta(minutes=30)), rid))
conn.commit()
print('第', rid, '筆改成 30 分鐘前')
"
```
等 1 分鐘（快取過期）再重新整理，「最近一筆 X 分鐘前」和標籤應該跟著變。

---

## 6. 在非營業時間測試

半夜或公休日想測試回報按鈕時：

1. 在 `.env` 加一行 `CROWD_SKIP_OPEN_CHECK=1`
2. 重新啟動 `python app.py`
3. 現在「休息中」的店也能回報了
4. **測完一定要把那一行刪掉**（或改成 `CROWD_SKIP_OPEN_CHECK=0`）再重新啟動。正式站的 `.env` 絕對不要加這一行

想看「這間店目前沒營業」的訊息，就是反過來：不設這個開關，找一間休息中的店按。

---

## 7. demo 練習：插入假資料

不想開好幾個瀏覽器時，用工具指令直接插入假回報（**只能在自己電腦用**，一定要加 `--local`）：
```
python tools/reviews_admin.py crowd-demo 12 --local              # 店家 12，4 筆隨機假回報
python tools/reviews_admin.py crowd-demo 12 --local 5 --level 3  # 5 筆都是「擠」→ 一定顯示「人多」
python tools/reviews_admin.py crowd-demo 12 --local 5 --level 1  # 5 筆都是「空」→ 一定顯示「人少」
```
- 每筆是不同的假裝置，時間分散在最近 2～40 分鐘，大約一半有填排隊分鐘
- 插入後打開 `/shop/12`，最多等 1 分鐘重新整理就會看到標籤
- 練習完清掉（只會刪 demo 假資料，不會動到真的回報）：
  ```
  python tools/reviews_admin.py crowd-clear-demo
  ```

建議的 demo 流程：先 `crowd-demo ... --level 1` 讓店顯示「人少」→ 現場用兩個瀏覽器各按一次「擠」→ 重新整理，標籤因為新回報權重比較高而改變。

---

## 8. 管理指令

```
python tools/reviews_admin.py reports-backup     # 備份 reports.db（人潮回報也在裡面）
python tools/reviews_admin.py crowd-delete 12 "2026-12-22 11:00" "2026-12-22 13:00"
                                                 # 刪除店家 12 這段時間（台北時間）的人潮回報，會先問確定嗎
```

## 9. 測完清理

- 假資料：`python tools/reviews_admin.py crowd-clear-demo`
- 自己用網頁按出來的回報：用 `crowd-delete` 刪掉測試那段時間的
- `.env` 的 `CROWD_SKIP_OPEN_CHECK` 記得刪掉
- 跑過 `crowd-history-demo` 的話，清完重新啟動 `python app.py`，統計圖才會馬上消失（統計快取 10 分鐘）

---

# 階段 3：人少優先排序、熱門時段統計圖

## 10. /info「人少優先」排序

先讓幾間店有不同的即時標籤（用第 7 節的指令）。店家代號換成 `/info?all=1` 前 20 張卡片裡的店：
```
python tools/reviews_admin.py crowd-demo 3 --local 5 --level 3   # 店家 3 → 人多
python tools/reviews_admin.py crowd-demo 5 --local 5 --level 1   # 店家 5 → 人少
python tools/reviews_admin.py crowd-demo 7 --local 5 --level 2   # 店家 7 → 普通
```
等 1 分鐘（即時標籤快取），打開 http://127.0.0.1:5000/info?all=1

| 步驟 | 要確認 |
|---|---|
| 排序選「人少優先」 | 卡片順序變成：人少 → 普通 → 人多 → 尚無即時回報；選單下方出現 12px 小字「依目前顯示的店家排序」 |
| 看「尚無即時回報」的那些店 | 彼此之間的順序跟「預設排序」時一樣 |
| 不允許定位（或按 F12 把定位關掉）再選「人少優先」 | 照樣能排，不會跳出要位置的視窗 |
| 改選「離我最近」 | 改成依距離排，小字消失 |
| 改回「預設排序」 | 回到原本順序 |
| 選「人少優先」後換個篩選條件（例如按一個標籤） | 頁面重新載入後，還是「人少優先」 |
| 按「幫我推薦」 | 排序列和小字一起藏起來；按「取消推薦」後又出現 |

## 11. 店家頁的「熱門時段」統計圖

1. 產生過去 4 週的假歷史資料（**只能在自己電腦用**，一定要加 `--local`）：
   ```
   python tools/reviews_admin.py crowd-history-demo 1 --local
   ```
   - 會照店家 1 的營業時間，在過去 27 天每天每個營業小時大約 70% 機率產生一筆回報
   - 平日午餐 12 點、晚餐 18 點最擠；週末晚餐 18～19 點最擠，切換分頁看得出差別
   - 每個分頁的最後一個營業小時故意幾乎沒有資料，用來看淺灰色的「回報不足」
   - 不會產生今天的資料，所以不影響即時標籤
2. **重新啟動 `python app.py`**（統計結果快取 10 分鐘，重新啟動最快）
3. 用手機寬度打開 http://127.0.0.1:5000/shop/1

| 要確認 | |
|---|---|
| 出現「熱門時段」卡片，有「平日」「週末」兩顆切換按鈕 | 今天是平日就預設選「平日」，週末就選「週末」 |
| 每一條長條 = 營業時間內的一個小時，下面標著幾點 | 長條越高越擠：空 33%、普通 67%、擠 100% |
| 現在這個小時的長條是桃紅色，數字也是桃紅色 | 只出現在「今天」那個分頁；現在沒營業就沒有桃紅色的長條 |
| 有幾條是矮矮的淺灰色 | 那個小時的回報不到 3 筆 |
| 圖下方小字 | 「長條越高越擠…」和「根據最近 4 週 N 筆回報」 |
| 按「週末」 | 換成週末的長條圖，不用重新載入頁面 |
| 430px 寬時 | 長條和小時數字不會擠在一起、不會超出卡片 |

4. 打開**另一間沒有假資料**的店（例如 `/shop/2`）：
   - 不畫圖，顯示「資料還不夠，幫忙回報一下」和三顆回報按鈕
   - 按其中一顆 → 一樣會出現「感謝回報！」（跟上面卡片的按鈕是同一套）
5. 自動測試：`python -m unittest tests.test_crowd -v`（`CrowdChartTest`、`CrowdStatsTest`）
6. 測完：`python tools/reviews_admin.py crowd-clear-demo`，再重新啟動 `python app.py`

## 12. 常數說明（都在 report_service.py 上方的「時段統計圖」那一段）

| 常數 | 預設 | 意思 | 調整的影響 |
|---|---|---|---|
| `CROWD_STATS_DAYS` | 28 | 統計最近幾天的回報 | 用 7 的倍數，平日、週末的天數才會固定。調大：資料比較多、但比較跟不上店家的變化 |
| `CROWD_STATS_MIN_REPORTS` | 3 | 一格（例如「平日 12 點」）至少幾筆才畫出高度 | 調小：圖比較快出現、但一兩個人就能決定結果；調大：比較可信、但要更多回報 |
| `CROWD_STATS_CACHE_SECONDS` | 600 | 統計結果每間店快取幾秒 | 歷史統計不需要即時；調小會比較常查資料庫 |

長條的文字（人少／普通／人多，螢幕閱讀器會念）跟即時標籤用同一組門檻：`CROWD_LOW_BELOW`（1.67）、`CROWD_HIGH_ABOVE`（2.33）。

### 統計圖怎麼算（demo 時可以這樣解釋）
1. 抓這間店最近 28 天的所有人潮回報
2. 每筆的時間從 UTC 換成台北時間，看它是平日還是週末、幾點，丟進對應的格子（例如「平日 12 點」）
3. 每格取 level（1 空、2 普通、3 擠）的**中位數**：排好取中間那個，一兩個人亂按不會把整格拉高
4. 某一格不到 3 筆就畫成淺灰色；整張圖沒有任何一格達到 3 筆，就不畫圖，改請大家幫忙回報
5. 高度 = 中位數 ÷ 3；「現在」每次打開頁面重新判斷，所以快取 10 分鐘也不會標錯小時

### 跟即時標籤有什麼不同
| | 即時標籤（階段 2） | 熱門時段（階段 3） |
|---|---|---|
| 看多久的資料 | 最近 45 分鐘 | 最近 28 天 |
| 新舊回報 | 越新權重越大（半衰期 15 分鐘） | 每筆一樣重要 |
| 算法 | 加權平均 | 每格中位數 |
| 回答的問題 | 「現在」人多嗎？ | 「通常」幾點人多？ |
