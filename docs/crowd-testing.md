# 人潮回報：本機測試步驟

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
