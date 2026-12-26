# 部署到 PythonAnywhere ＋ 安裝到手機（PWA）

目標：拿到一個 `https://你的帳號.pythonanywhere.com` 網址，手機打開後可以「加到主畫面」。

為什麼選 PythonAnywhere：
- 免費方案就能放一個 Flask 網站，而且有 https（PWA 和手機定位都需要 https）
- 免費帳號只能連到白名單上的網站，我們用到的 Google 服務（`.google.com`、`.googleapis.com`、`.googleusercontent.com`）都在白名單上
- 檔案會一直保存（不像某些平台重新啟動就清空），所以評論資料庫 `data/reviews.db`、帳號資料庫 `data/users.sqlite3` 可以直接放在上面
- 免費方案的網站**每個月要手動續期一次**（見最後一段）

> PythonAnywhere 的按鈕名稱可能跟這裡寫的稍有不同，照意思找就好。

---

## 0. 先在電腦上測 PWA（不用部署）

在電腦上執行 `python app.py`，用 **Chrome** 打開 http://127.0.0.1:5000 ：
1. 按 `F12` 開開發人員工具 → **Application** 分頁
2. 左邊 **Manifest**：看得到 NTHU EAT 的名稱和圖示，下面沒有紅色錯誤
3. 左邊 **Service workers**：`sw.js` 的狀態是 activated
4. 網址列右邊會出現「安裝」的小圖示，按下去，電腦上就會多一個 NTHU EAT app

> 電腦上的 `127.0.0.1` 被瀏覽器當成安全網址，所以可以測。
> 手機連你電腦的 `http://192.168.x.x` 就不行，一定要部署成 https。

---

## 1. 先把程式推上 GitHub

PythonAnywhere 會從 GitHub 下載程式。用 TortoiseGit 把 `main` **commit 並 push**（`Branch_flask` 已在 PR #15 併進 main，不再使用）。

> ⚠️ commit 前確認 `data/reviews.db`、`data/reports.db`、`data/users.sqlite3`（你電腦上的測試資料）**沒有**被加進去，`.gitignore` 已經擋掉它們。

---

## 2. 註冊 PythonAnywhere

到 https://www.pythonanywhere.com 註冊免費的 **Beginner** 帳號。
帳號名稱會變成網址，例如帳號 `nthueat` → `https://nthueat.pythonanywhere.com`，取個好記的。

---

## 3. 下載程式、安裝套件

登入後到 **Consoles** → 開一個 **Bash** console，一行一行輸入：

```bash
git clone https://github.com/nicolaschyhc/food-explorer.git
cd food-explorer
git checkout main

mkvirtualenv nthu-eat --python=python3.11 --system-site-packages
pip install --no-cache-dir -r requirements.txt
```

- `git clone` 如果要你輸入帳號密碼，代表 repo 是私人的：帳號填 GitHub 帳號，**密碼要填 GitHub 的 Personal Access Token**（GitHub → Settings → Developer settings → Personal access tokens 產生），不是你的登入密碼
- `mkvirtualenv` 會建立一個獨立的 Python 環境，之後打開 console 要用它時輸入 `workon nthu-eat`
- `--system-site-packages`：直接共用 PythonAnywhere 已經內建的套件（例如 pandas、flask），`--no-cache-dir`：不留下載快取。免費帳號只有 512 MB，這兩個參數能省下很多空間

---

## 4. 放上金鑰（不在 GitHub 上，要手動上傳）

到 **Files** 分頁：
1. 進到 `/home/你的帳號/food-explorer/`
2. 建一個資料夾 `.streamlit`，進去之後 **Upload a file**，上傳你電腦裡的 `.streamlit/secrets.toml`
3. 回到 `food-explorer/`，新增一個檔案 `.env`，內容一行：
   ```
   SECRET_KEY=這裡隨便打一串很長的英數亂碼
   SESSION_COOKIE_SECURE=true
   ADMIN_USERNAMES=組長的帳號,另一個組員的帳號
   REPORT_HASH_SALT=這裡再打另一串很長的英數亂碼（不要跟 SECRET_KEY 一樣）
   VAPID_PUBLIC_KEY=（推播通知的公鑰，見下面說明）
   VAPID_PRIVATE_KEY=（推播通知的私鑰）
   VAPID_SUBJECT=mailto:你們的聯絡信箱
   ```

   - `ADMIN_USERNAMES`：能進回報後台 `/admin/reports` 的帳號（先在網站上註冊好），逗號分隔、不分大小寫。其他人打開後台網址只會看到「找不到這個頁面」。
   - `REPORT_HASH_SALT`：回報的匿名裝置代碼雜湊用的鹽。**設定後不要再改**，改了舊回報的裝置代碼會對不起來。
   - `VAPID_*` 三行：推播通知（好友訊息、群組邀請、投票）用的金鑰。在自己電腦跑 `python tools/make_vapid_keys.py`，把印出來的三行貼進來（`VAPID_SUBJECT` 改成真的信箱）。
     - **本機和正式站用同一組**，而且**只產生一次**：換掉金鑰後，大家已開啟的通知都會失效，要到個人資料頁重新開啟
     - `VAPID_PRIVATE_KEY` 是機密，不要 commit、不要貼到群組
     - 不填這三行也可以：推播功能會整個關閉（個人資料頁不顯示開關），其他功能照常
     - PythonAnywhere 免費帳號只能連白名單上的網站：Android、Chrome 用的 Google 推播服務（`fcm.googleapis.com`）連得到；iPhone 的 `web.push.apple.com` 可能不在白名單上，iPhone 會收不到
   - 回報存在 `data/reports.db`，網站第一次啟動時自動建立；備份和匯出：
     ```
     python tools/reviews_admin.py reports-backup
     python tools/reviews_admin.py reports-export 回報.csv
     ```

登入帳號存於 `data/users.sqlite3`。PythonAnywhere 的專案目錄會保留此檔，但請勿刪除或覆蓋；建議定期備份。若更改資料庫位置，請在 `.env` 加上 `AUTH_DATABASE_PATH=/home/你的帳號/food-explorer/data/users.sqlite3`。

---

## 4.5 把舊評論搬進資料庫（只要做一次）

評論改存在 SQLite 資料庫 `data/reviews.db`。第一次部署（或從舊的試算表版本更新上來）時，把舊的 Google 試算表評論搬進來：

```bash
cd ~/food-explorer
workon nthu-eat
python tools/reviews_admin.py import-sheet
python tools/reviews_admin.py list
```

- `import-sheet` 會用 secrets.toml 裡原本的服務帳戶設定讀 `reviews` 分頁，最後印出「新增幾則、略過幾則」，數字應該跟試算表的評論數一樣
- 不小心多跑一次也沒關係，已經搬過的評論會自動略過
- 不想搬舊評論就跳過這步，網站第一次有人送出評論時會自動建立空的資料庫

---

## 5. 建立網站

到 **Web** 分頁 → **Add a new web app**：
1. 網域用預設的 `你的帳號.pythonanywhere.com` → Next
2. 選 **Manual configuration**（⚠️ 不要選「Flask」，那個會幫你建一個新的空專案）
3. 選 **Python 3.11** → Next

建立後，在同一頁往下設定：

| 欄位 | 填什麼 |
|---|---|
| **Source code** | `/home/你的帳號/food-explorer` |
| **Working directory** | `/home/你的帳號/food-explorer` |
| **Virtualenv** | `/home/你的帳號/.virtualenvs/nthu-eat` |
| **Force HTTPS** | 打開（Enabled） |

**WSGI configuration file**：點那個 `.py` 檔的連結，**全部刪掉**，換成下面這幾行（`你的帳號` 要改掉），然後 Save：

```python
import sys

path = "/home/你的帳號/food-explorer"
if path not in sys.path:
    sys.path.insert(0, path)

from app import app as application  # PythonAnywhere 規定變數名稱要叫 application
```

最後按頁面最上面綠色的 **Reload**。

---

## 6. 確認

打開 `https://你的帳號.pythonanywhere.com`：
- [ ] 首頁、店家資訊、骰子、評分留言都打得開
- [ ] 店家資訊頁上方**沒有**黃色的「目前讀的是本機的 data/restaurants.csv」警告（有的話代表 secrets.toml 沒放對位置）
- [ ] 看得到地圖
- [ ] 評分留言頁看得到搬過來的舊評論
- [ ] 送出一則測試評論，在 Bash console 用 `python tools/reviews_admin.py list` 看得到它，再用 `python tools/reviews_admin.py delete 編號` 刪掉
- [ ] 骰子頁的「🎡 轉盤」會轉、停下後顯示店家；店家資訊頁的「✨ 幫我推薦」會列出依分數排序的店
- [ ] 管理員能進回報後台（步驟見下面「設定管理員帳號」）

### 設定管理員帳號

本機電腦註冊的帳號存在自己電腦的 `data/users.sqlite3`，**不會跟著上傳**，所以網站上要重新註冊一次：

1. 打開 `https://你的帳號.pythonanywhere.com/register`，用 `.env` 裡 `ADMIN_USERNAMES` 寫的**使用者名稱**註冊（不是顯示名稱；不分大小寫），密碼自己設
2. 登入後，每頁最下面會出現「**回報後台**」，點進去就是 `/admin/reports`
3. 沒看到的話檢查：
   - `.env` 的 `ADMIN_USERNAMES` 有沒有拼對
   - 改完 `.env` 有沒有到 Web 分頁按 **Reload**（程式只在啟動時讀一次 `.env`）
   - 登入的是不是那個使用者名稱
4. 之後要新增管理員：在 `.env` 改成 `ADMIN_USERNAMES=帳號1,帳號2` → 按 **Reload** → 請那位組員用該帳號註冊、登入

> `SECRET_KEY` 一定要在 `.env` 填自己的亂碼。沒填時程式會改用開發用的預設值 `dev-only-change-me`，網站能開，但這串字大家都看得到，別人可以偽造登入狀態。

**出現錯誤（Something went wrong）時**：Web 分頁的 **Log files** → 打開 **Error log**，看最下面幾行，把錯誤訊息貼給 Claude 問。

---

## 7. 安裝到手機

- **Android（Chrome）**：打開網址 → 右上角 ⋮ → **安裝應用程式**（或「加到主畫面」）
- **iPhone（Safari）**：打開網址 → 下方 **分享** 按鈕 → **加入主畫面**

裝好後從主畫面打開，會是全螢幕、沒有網址列。開飛航模式再打開，會看到「暫時連不上網站」的熊貓頁面，代表離線功能正常。

---

## 之後怎麼更新網站

每次在 GitHub 上有新的修改：
1. **Consoles** → 打開 Bash console：
   ```bash
   cd food-explorer
   git pull
   workon nthu-eat
   pip install -r requirements.txt   # 只有 requirements.txt 有改時才需要
   ```
2. **Web** 分頁 → 按 **Reload**

`git pull` 不會動到 `data/reviews.db`、`data/reports.db` 和 `data/users.sqlite3`（它們被 `.gitignore` 擋掉、不在 GitHub 上），所以更新程式不會弄丟評論、回報和帳號。
**第一次更新到有回報系統的版本時**，記得先在 `.env` 加上 `ADMIN_USERNAMES`、`REPORT_HASH_SALT`（見上面第 4 步），再按 Reload。
**從舊的試算表版本第一次更新上來時**，pull 完記得做一次上面的「4.5 把舊評論搬進資料庫」。
**第一次更新到有推播通知的版本時**：
1. 在 Bash console 跑 `workon nthu-eat` 後 `pip install --no-cache-dir pywebpush`（`--no-cache-dir` 省空間）
2. 在 `.env` 加上 `VAPID_PUBLIC_KEY`、`VAPID_PRIVATE_KEY`、`VAPID_SUBJECT`（見上面第 4 步），再按 Reload
3. 手機上測試：打開 app → 個人資料頁「推播通知」按「開啟」→ 把 app 完全關掉 → 請組員傳訊息給你，應該會跳出「（名字） 傳了訊息給你」。詳細步驟和收不到時怎麼查，見 `docs/push-testing.md`
4. 用 PWABuilder 打包的 APK 收不到通知時：Android 13 以上要允許 app 的通知權限；打包時把 notification delegation（通知委派）打開，再重新打包

如果改了 `static/style.css`，手機上卻還是舊樣式：把 `static/sw.js` 最上面的 `VERSION` 改成下一個數字（例如 `"v2"`），再部署一次。

## 管理評論（刪不當留言、備份）

評論只存在伺服器上的 `data/reviews.db` 這一個檔案裡，**要記得定期備份**。在 Bash console：

```bash
cd ~/food-explorer && workon nthu-eat
python tools/reviews_admin.py list            # 看最新評論和編號
python tools/reviews_admin.py delete 7        # 刪除編號 7（會先問你確定嗎）
python tools/reviews_admin.py backup          # 備份到 data/backups/
python tools/reviews_admin.py export reviews.csv   # 匯出成 CSV，用 Files 分頁下載到電腦
```

- 備份建議每週一次，或 Demo 前做一次。備份檔再從 **Files** 分頁下載一份到自己電腦
- `data/backups/` 裡的舊備份記得偶爾刪掉，免費帳號只有 512 MB
- 要還原：把備份檔改名成 `reviews.db`，覆蓋 `data/reviews.db`，再到 Web 分頁按 Reload

## 管理人潮回報（處理惡意灌資料）

人潮回報存在 `data/reports.db`，`reports-backup` 會一起備份。發現有人灌假資料時：

```bash
cd ~/food-explorer && workon nthu-eat
python tools/reviews_admin.py reports-backup
python tools/reviews_admin.py crowd-delete 12 "2026-12-22 11:00" "2026-12-22 13:00"   # 台北時間，會先問確定嗎
```

- ⚠️ `crowd-demo`（插入假資料）**只能在自己電腦用**，正式站不要執行（程式偵測到 PythonAnywhere 也會拒絕）
- ⚠️ 正式站的 `.env` **不要**加 `CROWD_SKIP_OPEN_CHECK`（那是本機測試用，會讓沒營業的店也能回報）
- 刪完後網站最多 1 分鐘才會更新標籤（快取）

## Demo：人潮回報怎麼呈現

正式站不能用 `crowd-demo` 插假資料，所以 demo 時用**真的裝置現場回報**。大約 5 分鐘。

### 事前準備（demo 前一天到當天）

1. **更新正式站**：照「之後怎麼更新網站」`git pull` → Reload。人潮回報的資料表會在網站啟動時自動建立，`.env` 不用加新設定（`REPORT_HASH_SALT` 要已經設好）
2. **手機拿到新版**：手機打開網站，重新整理兩次（第一次讓 service worker 下載新版，第二次才會用新版）。看到卡片上有「現在人多嗎？」就對了
3. **選一間「demo 那個時段一定有營業」的店**，記下店家代號（網址 `/shop/12` 的 12）
   - 沒營業的店會被拒收，這正好可以當成 demo 的一個環節，但**主要示範的店一定要有營業**
   - 試算表沒填營業時間的店不會被擋（無法判斷），臨時找不到店時可以用它
4. **準備 2～3 個「裝置」**：自己的手機、組員的手機，或筆電的一般視窗加無痕視窗
   - **不要登入同一個帳號**。登入同一個帳號的話，換裝置還是算同一個人；最簡單是全部不登入
   - 同一個瀏覽器的多個無痕視窗算同一台裝置
5. **彩排用另一間店**，不要用 demo 那間：
   - 同一台裝置 20 分鐘內不能對同一間店再回報
   - 彩排的回報會在標籤上留 45 分鐘
   - 真的用到了，就用上面的 `crowd-delete` 刪掉那段時間的回報

### 現場流程（建議順序）

| 步驟 | 操作 | 要講的重點 |
|---|---|---|
| 1 | 打開 demo 店的卡片或店家頁 | 現在顯示「👥 尚無即時回報」：要 2 個以上不同裝置回報才顯示，避免一個人說了算 |
| 2 | **裝置 A** 按「擠」→ 排隊補填 `10` | 不用重新載入頁面（fetch）；排隊分鐘是選填，不填也算完成 |
| 3 | 裝置 A 重新整理 | 1 個人回報還是「尚無即時回報」 |
| 4 | 裝置 A 再按一次同一間店 | 被擋：「20 分鐘內已經回報過」，這是防洗版 |
| 5 | **裝置 B** 按「擠」→ 補填 `20` | 第二個人回報 |
| 6 | 兩台都重新整理 | 出現「👥 人多　排隊約 15 分鐘　2 人回報 · 最近一筆 不到 1 分鐘前」。15 分鐘是 10 和 20 的中位數 |
| 7 | 按一間「🔴 休息中」的店 | 「這間店目前沒營業」：用台北時間判斷營業時段，避免亂報 |
| 8 | （選做）手機開飛航模式再按 | 「目前離線，請連線後再送」 |
| 9 | 口頭說明計算方式和隱私（見下面） | |

### 計算方式（被問到時這樣講）

- 只看**最近 45 分鐘**的回報
- **越新越重要**：權重 = 0.5 ^（經過分鐘 ÷ 15）。剛送出 = 1、15 分鐘前 = 0.5、30 分鐘前 = 0.25
- 加權平均 level（1 空、2 普通、3 擠）：< 1.67 人少、1.67～2.33 普通、> 2.33 人多
- 例子：A 剛剛說擠、B 30 分鐘前說空 → (3×1 + 1×0.25) ÷ 1.25 = 2.6 → 人多（新的回報贏）
- 排隊時間取**中位數**：有人亂填 120 分鐘也不會被拉高太多
- 效能：一頁 20 張卡片只查 1 次資料庫，結果快取 1 分鐘；有人回報時會清掉那間店的快取，所以重新整理馬上看得到

### 隱私與防濫用（評審常問）

- **位置不離開手機**：回報不帶座標，也不做「到店才能回報」的驗證
- 不存 IP；裝置只存「加鹽雜湊」後的代碼，資料庫外流也反推不回去
- 限頻：同裝置同一間店 20 分鐘 1 筆、每小時最多 10 筆；不營業的店拒收
- 真的有人灌資料：管理員用 `crowd-delete` 刪掉那段時間的回報

### 注意事項

- **網路不穩的備案**：在自己筆電跑本機版（`python app.py`），用 `python tools/reviews_admin.py crowd-demo 店家代號 --local 5 --level 1` 先讓店顯示「人少」，再現場用兩個瀏覽器按「擠」，看標籤變化。詳細步驟見 `docs/crowd-testing.md` 第 7 節
- **demo 的時間點**：要在 demo 那間店的營業時間內，例如午餐 11:00～14:00 最保險；營業時間以試算表上填的為準
- 標籤上的「最近一筆 X 分鐘前」最多會慢 1 分鐘（快取），不影響 demo
- 正式站**不要**為了 demo 在 `.env` 加 `CROWD_SKIP_OPEN_CHECK`；改了也要記得改回來並 Reload
- demo 結束後的真實回報可以留著（45 分鐘後自然不會再算進標籤）；想清掉就用 `crowd-delete`

## 每個月續期

免費方案的網站大約一個月沒續期就會停止。到 **Web** 分頁，按 **Run until 1 month from today** 就好。可以在行事曆設每月提醒。

## 儲存空間快滿了

免費帳號只有 512 MB，占最多的通常是套件和 pip 的下載快取，不是我們的程式。先看是誰在占空間：
```bash
du -sh ~/.cache ~/.virtualenvs ~/food-explorer 2>/dev/null
```

**1. 刪掉 pip 的下載快取**（對網站沒有影響）：
```bash
rm -rf ~/.cache/pip
```

**2. 如果當初建虛擬環境時沒加 `--system-site-packages`**，重建一次，改成共用 PythonAnywhere 內建的套件：
```bash
deactivate
rmvirtualenv nthu-eat
mkvirtualenv nthu-eat --python=python3.11 --system-site-packages
cd ~/food-explorer
pip install --no-cache-dir -r requirements.txt
```
重建後到 **Web** 分頁按 **Reload**。

**3. 刪掉舊的評論備份**：`ls -lh ~/food-explorer/data/backups/` 看有哪些，留最近幾份就好。

## PWA 相關的檔案

| 檔案 | 用途 |
|---|---|
| `static/manifest.webmanifest` | app 的名稱、圖示、顏色、打開時的樣子 |
| `static/sw.js` | service worker：快取樣式和圖示、沒網路時顯示離線頁 |
| `static/icons/` | app 圖示（目前是暫時的文字圖示，有 logo 後用同樣尺寸替換） |
| `templates/offline.html` | 離線頁面 |
| `templates/base.html` | 最上面連到 manifest，最下面註冊 service worker |
| `app.py` 的 `/sw.js`、`/offline` | service worker 要從網站根目錄提供，所以另外開路由 |

**換成正式 logo 圖示**：準備一張正方形的 logo，做成 `icon-192.png`（192×192）、`icon-512.png`（512×512）、`apple-touch-icon.png`（180×180），以及 `maskable-512.png`（512×512，重要內容要縮在中間 80% 的範圍內，因為 Android 會把圖示裁成圓形），覆蓋 `static/icons/` 裡的同名檔案。
