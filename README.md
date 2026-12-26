# NTHU EAT：校園美食探索

幫清大（與交大光復校區）的同學決定「今天吃什麼」的網站。
**Google Maps 告訴你附近有哪些店，我們幫你決定吃哪一間。**

目前有五個功能：

| 功能 | 網址 | 做什麼 |
|---|---|---|
| 店家資訊 | `/info` | 搜尋、標籤篩選、預算、只看營業中、依距離排序（離我最近）、Hot 熱門店家、地圖、✨ 幫我推薦（依距離、評價、預算加權排名） |
| 3D 校園地圖 | `/map` | 可旋轉、傾斜的地圖；店家圓點顯示營業狀態、有店家的建築標色；營業中／類別篩選、店家抽屜（電腦版是左側欄）、我的位置與距離排序 |
| 吃什麼骰子 | `/dice` | 選類別和預算，隨機抽一間（Roll），或轉 🎡 轉盤（推薦分數最高的 8 家，分數越高越容易中） |
| 評分留言 | `/review` | 幫店家打分數、留言，看最新評論 |
| 找朋友 | `/friends` | 登入後用好友代碼或顯示名稱搜尋、送出好友邀請、管理邀請和查看好友在線狀態 |

使用者可透過 `/register` 註冊、`/login` 登入；未登入也能瀏覽既有美食功能。好友搜尋只顯示顯示名稱和好友代碼，不會公開登入用的 username。好友在線狀態依最近兩分鐘內的活動心跳判斷。

技術：**Python + Flask**（後端）、**HTML / CSS / JavaScript**（畫面）、**Google 試算表**（店家資料）、**SQLite**（評論、帳號、好友關係）。

---

## 1. 第一次跑起來（10 分鐘）

### 需要先安裝
- **Python 3.10 以上**：在終端機輸入 `python --version` 確認
- **Git + TortoiseGit**：拿程式碼、上傳修改用

### 步驟（Windows PowerShell）
```powershell
# 1. 進到專案資料夾
cd 你的路徑\food-explorer

# 2. 確認在 main 分支（用 TortoiseGit：右鍵 → TortoiseGit → Switch/Checkout → main）

# 3. 安裝需要的套件（只要第一次做，或 requirements.txt 有變動時再做）
pip install -r requirements.txt

# 4. 啟動
python app.py
```
看到 `Running on http://127.0.0.1:5000` 就成功了。用瀏覽器打開這個網址。
要停止就在終端機按 `Ctrl + C`。

### 金鑰設定
程式需要讀取 Google 試算表和金鑰，這些**不在 GitHub 上**（不能公開）。
跟組員要一份 **`.streamlit/secrets.toml`**，放進專案資料夾的 `.streamlit/` 裡就好，不用另外設定。

> 沒有 secrets.toml 也能跑：程式會改讀 `data/restaurants.csv`（舊的範例資料，只有 9 間店），
> 頁面上方會出現黃色警告提醒你。

### 帳號登入設定

- 使用者資料預設存於 `data/users.sqlite3`，此檔案不會提交到 Git。
- 好友邀請與關係也存在帳號資料庫；程式啟動時會為舊資料庫補上好友功能所需欄位與資料表，不會清除既有帳號。
- 複製 `.env.example` 為 `.env`，設定一組專用且隨機的 `SECRET_KEY`；不可在正式網站使用預設開發密鑰。
- HTTPS 部署時設定 `SESSION_COOKIE_SECURE=true`。登入狀態以 Flask 簽章 Cookie 保存 30 天，Cookie 有 HttpOnly 和 SameSite 保護。
- 若部署環境會清除應用程式資料夾，請將 `AUTH_DATABASE_PATH` 指向持久化磁碟，並定期備份 SQLite 資料庫。
- 登入/註冊目前沒有內建頻率限制；正式對外服務前，應在反向代理或應用程式加入限流，避免暴力嘗試。

---

## 2. 檔案在做什麼

```
food-explorer/
├── app.py              ← 主程式：「哪個網址 → 執行哪個函式 → 用哪個模板顯示」
├── auth_service.py     ← 帳號、好友資料庫；密碼雜湊、註冊登入與好友邀請邏輯
├── config.py           ← 讀設定和金鑰（先找 .env，再找 .streamlit/secrets.toml）
├── utils.py            ← 共用函式：讀店家資料、判斷營業中、標籤、價格、地圖座標
├── review_service.py   ← 評論的規則：檢查格式、防洗版、搜尋
├── review_store.py     ← 評論存在哪裡：SQLite 資料庫 data/reviews.db
├── recommend.py        ← 加權推薦裡不需要位置的部分：評價、預算符合度、四個模式的權重
├── report_service.py   ← 使用者回報的規則：驗證、防機器人、限頻、裝置代碼雜湊、後台清單
├── report_store.py     ← 回報存在哪裡：SQLite 資料庫 data/reports.db
├── time_utils.py       ← 時間工具：存資料庫用 UTC、顯示和判斷營業時段用台北時間
├── places_api.py       ← 查 Google Places 的即時營業狀態、評分
├── push_service.py     ← 推播通知：存訂閱、好友傳訊息和群組邀請／投票時送通知到手機（app 關著也收得到）
├── templates/          ← HTML 模板（畫面的「結構」）
│   ├── base.html           每一頁共用的外框與左側滑出導覽選單
│   ├── home.html           首頁
│   ├── login.html          登入
│   ├── register.html       註冊
│   ├── friends.html        好友邀請、好友列表、新增好友
│   ├── info.html           店家資訊
│   ├── shop.html           單一店家頁（Google 即時資訊＋評論）
│   ├── dice.html           骰子
│   ├── review.html         評分留言
│   ├── map.html            3D 校園地圖（只放地圖的框，真正畫地圖的是 static/map3d.js）
│   ├── message.html        錯誤或提示訊息
│   ├── offline.html        沒有網路時顯示的頁面
│   ├── _map.html           共用的地圖（底線開頭 = 給別的模板引用的小零件）
│   ├── _review_card.html   共用的評論卡片
│   ├── _rec_score.html     推薦分數（桃紅大字＋距離、評價、預算符合度三條量尺）
│   ├── _mode_picker.html   推薦模式四顆按鈕（平衡／趕時間／想吃好的／月底省錢）
│   ├── _rec_panel.html     店家資訊頁的「幫我推薦」區塊
│   ├── _dice_result.html   骰子結果卡片（Roll 和轉盤共用）
│   ├── report_bug.html     回報問題（頁尾連結）
│   ├── report_shop.html    回報店家資訊有誤（店家卡片、店家頁的按鈕）
│   ├── report_new_shop.html 建議新增店家
│   ├── _report_common.html 回報表單共用：隱藏欄位、「會記錄什麼」說明
│   └── admin_reports.html  回報後台（只有 ADMIN_USERNAMES 的帳號進得來）
├── static/
│   ├── style.css       ← 全站樣式（畫面的「外觀」：顏色、大小、排版）
│   ├── map3d.js        ← 3D 校園地圖（MapLibre GL JS）：店家圓點、建築標色、篩選、店家抽屜、我的位置；顏色都在檔案上方的 COLORS
│   ├── map.js          ← 其他頁面的小地圖（Leaflet），跟 map3d.js 無關
│   ├── geo.js          ← GPS 定位與距離的共用工具（window.FoodGeo），店家頁（info.js）和 3D 地圖都用它
│   ├── info.js         ← 店家頁的「📍 定位」按鈕和「離我最近」排序
│   ├── recommend.js    ← 推薦分數的瀏覽器計算（window.FoodRec：距離符合度、排名、轉盤權重）＋「幫我推薦」按鈕
│   ├── wheel.js        ← 骰子頁的轉盤：畫轉盤、轉動動畫、抽籤
│   ├── auth.js         ← 登入註冊表單互動（顯示密碼、送出狀態）
│   ├── report.js       ← 回報和評論表單：離線時擋下送出、營業時間格式提示
│   ├── navigation.js   ← 左側滑出選單與好友在線狀態心跳
│   ├── notifications.js ← 右上角的通知鈴鐺和通知列表（登入後每一頁都有）
│   ├── push.js         ← 個人資料頁的「推播通知」開關
│   ├── manifest.webmanifest  ← PWA：app 名稱、圖示、顏色
│   ├── sw.js           ← PWA：service worker（快取、離線頁面、顯示推播通知）
│   └── icons/          ← app 圖示
├── tools/
│   ├── reviews_admin.py ← 管理評論資料庫：看評論、刪留言、備份、匯出、搬舊資料；也能備份、匯出回報資料庫
│   ├── make_vapid_keys.py ← 產生推播通知用的金鑰（只要跑一次）
│   ├── check_shop_status.py ← 用 Google 檢查試算表的店有沒有歇業、搬家（只列清單，不改試算表）
│   └── …               ← 一次性工具（補 place_id、從 OpenStreetMap 找店家），用法寫在檔案開頭
├── data/               ← 離線測試用的範例資料；reviews.db、reports.db、users.sqlite3（資料庫，不在 GitHub 上）
├── docs/report-testing.md ← 回報系統的本機測試步驟
├── requirements.txt    ← 需要安裝的套件清單
├── tests/              ← 自動測試（python -m unittest discover -s tests）：登入註冊、好友、評論資料庫、推薦分數
├── CLAUDE.md           ← 給 Claude Code 看的專案說明與規則
├── DEPLOY.md           ← 部署到 PythonAnywhere、安裝到手機的步驟
└── .streamlit/secrets.toml  ← 金鑰（不在 GitHub 上，跟組員拿）
```

### 一個請求怎麼跑完
以使用者打開 `/info?cat=台式` 為例：

```
瀏覽器打開 /info?cat=台式
   ↓
app.py 的 info() 被呼叫（因為上面寫了 @app.route("/info")）
   ↓
用 request.args 讀到 cat = "台式"
   ↓
呼叫 utils.py 的 load_restaurants() 讀店家，再用 filter_by_tags() 篩選
   ↓
render_template("info.html", shops=...) 把資料塞進模板
   ↓
瀏覽器收到 HTML，加上 style.css 的樣式，顯示出來
```

**記住這個分工：** 計算放 `.py`，畫面放 `templates/`，樣式放 `static/style.css`。

### 3D 地圖怎麼知道「店在哪棟建築」：point-in-polygon
3D 校園地圖（`/map`，程式在 `static/map3d.js`）會把「有店家的建築」塗成強調色，點建築就列出裡面的店。
但地圖資料只知道兩件事：店家的**座標**（試算表的 `lat` / `lon`），和建築的**外框**（底圖 OpenFreeMap 的一串頂點）。
哪間店在哪棟裡，要自己算，這個問題就叫 **point-in-polygon（點在多邊形內）**。

**做法：射線法（ray casting）**
> 從店家的位置往右畫一條水平線，數它穿過建築外框幾次：**奇數次 → 在裡面；偶數次 → 在外面。**

```
  ┌────────────┐
  │   ★ ───────┼──→   穿過 1 次（奇數）→ ★ 在建築裡
  │            │
  └────────────┘
★ ──→ ┌──────┐ ──→    穿過 2 次（偶數）→ ★ 在建築外
      └──────┘
```

就像從屋內走到屋外一定要穿過牆 1 次；從屋外經過一棟建築，一定是穿進去又穿出來（偶數次）。

程式（`pointInPolygon` 函式）一條一條邊檢查，兩個條件都成立就算「穿過一次」：
1. 這條邊一端在店家上方、一端在下方（水平線才碰得到它）
2. 水平線碰到這條邊的位置，在店家的右邊

**為什麼不能只比「最大、最小經緯度」？** 建築常常不是長方形，例如 L 形建築的缺角，雖然在範圍裡，其實不在建築裡。
所以程式先用範圍快速排除離很遠的建築（比較快），剩下的再用射線法精確判斷。
有中庭（洞）的建築也不用另外處理：點在中庭時會多穿過中庭的邊一次，變成偶數，自然判斷為「外面」。

**另外兩個要注意的地方**
- 底圖是一格一格的「圖磚」，跨過邊界的建築會被切成好幾塊；程式會把來自不同圖磚、互相重疊的塊拼回同一棟。
- 建築名稱用店家的 `building` 欄；同一棟裡寫法不一致時，用出現最多次的那個。
  想自己修正建築外框或名稱，可以放一個 `static/campus_buildings.geojson`（屬性有 `name`、`height`），裡面的建築會優先使用；沒有這個檔案也能正常運作。

### 3D 地圖的排版：店家抽屜、篩選、我的位置
程式都在 `static/map3d.js` 的「第 3 階段」那一段，樣式在 `static/style.css` 的「3D 校園地圖」那一段。

**手機和電腦用同一份 HTML**
`templates/map.html` 只有一份。差別全靠 `style.css` 的 `@media (min-width: 768px)`：
- 手機：抽屜固定在畫面底部（在導覽列上面），可以拉成三段
- 電腦：同一個抽屜變成地圖左邊 320px 寬的一欄，地圖在右邊（用 CSS grid 排成兩欄）

#### 抽屜的三段切換
| 狀態（CSS class） | 高度 | 用途 |
|---|---|---|
| `collapsed` 收起 | 64px，只露出標題列 | 預設；看得到大部分地圖 |
| `half` 半開 | 螢幕高度 45% | 點建築時自動切到這裡 |
| `full` 全開 | 螢幕高度 85% | 清單可以捲動 |

1. **高度由 CSS 決定，JS 只換 class。** `setDrawer("half")` 就是把 class 換成 `half`；CSS 的 `transition` 讓高度平滑變化。
2. **點一下標題列**：依序「收起 → 半開 → 全開 → 收起」。
3. **拖曳**用 pointer 事件（滑鼠和手指通用，不用寫兩套）：
   - 按下：記住手指的起點和抽屜原本的高度
   - 移動：抽屜高度直接跟著手指走（暫時寫在 `style.height`）
   - 放開：比較現在的高度和三段的高度，跳到最接近的那一段
   - 手指移動不到 5px，就當成「點一下」
4. **拖抽屜時地圖不會跟著動**：抽屜不在地圖的框裡面，標題列又設了 `touch-action: none`，瀏覽器就不會拿這個手勢去捲頁面或拖地圖，只交給我們的拖曳程式。
5. **右下角的來源標示（OpenFreeMap / OpenStreetMap）不會被擋住**：每次切換或拖曳，程式都會量「抽屜蓋住地圖幾 px」，存進 CSS 變數 `--drawer-overlap`，來源標示就往上移同樣的距離。（全開時整張地圖都被蓋住，標示也一起被蓋住。）

#### 篩選：圓點、建築、清單怎麼保持一致
篩選列有「營業中」和各個類別。類別按鈕是從店家資料自動產生的（依店家數由多到少排），不是寫死的；類別可以多選，顯示「符合任何一個」的店。

核心是**一個 `state` 物件 + 一個 `refresh()` 函式**：

```
使用者按篩選 / 點建築 / 拿到位置 / 地圖移動後建築重算完
   ↓
只改 state（營業中？選了哪些類別？正在看哪棟？我的位置？）
   ↓
呼叫 refresh()
   ↓
用 passesFilter() 算出「符合篩選的店」── 一份清單
   ├─→ ① 店家圓點：只畫這些店
   ├─→ ② 建築顏色：裡面還有符合的店，才塗強調色
   └─→ ③ 抽屜清單：列出這些店（正在看某棟建築時，只列那棟的）
```

- **為什麼一定一致？** 三個地方用的是「同一份」清單，不會出現「圓點篩掉了、清單還在」的情況。
- **為什麼按篩選很快？** 「每間店在哪棟建築」（point-in-polygon）很花時間，只在地圖移動後重算一次，結果記在 `buildingInfo`。按篩選時只是從記好的結果裡挑，不用重跑。
- **篩選後正在看的建築沒有符合的店了**：自動回到「全部店家」。

#### 我的位置
- 地圖右側的「📍」按鈕。定位重用 `static/geo.js` 的 `getPosition()`（透過 `window.FoodGeo`），沒有另外寫一套。
- 拿到位置後：畫藍點和誤差範圍圓圈，地圖 `flyTo` 飛過去，清單每間店顯示距離，並由近到遠排序。
  - 距離：Haversine 公式算直線距離（`static/geo.js` 的 `distanceM`，店家頁也用同一個函式）
  - 步行時間：每分鐘 80 公尺 × 繞路係數 1.3，常數只寫在 `static/geo.js`（全站共用，改一個地方就好）
  - 沒有位置時，清單排序是「營業中的優先，再依店名」
- 之前已經允許過定位：一進頁面就自動排序（不會移動地圖）；沒允許過就等使用者按按鈕。
- 拒絕或定位失敗：畫面上方跳出一行提示，其他功能照常。
- **隱私**：位置只在瀏覽器裡計算，不會傳給伺服器；只在瀏覽器暫存 5 分鐘（見下一節）。
- 「↺」按鈕：重設視角，回到一開始的範圍、傾斜 50 度、朝正北。
- 手機版藏起 MapLibre 的縮放／指北針按鈕：抽屜半開時地圖只剩一小塊，按鈕太多會疊在一起；手機可以用兩指縮放和旋轉，「↺」也會轉回正北。

### 定位與距離：geo.js 怎麼運作
店家頁（`/info`）和 3D 地圖（`/map`）都用 `static/geo.js` 的函式，透過 `window.FoodGeo` 呼叫：

| 函式 | 做什麼 |
|---|---|
| `getPosition()` | 向瀏覽器要現在的位置（第一次會跳出詢問視窗） |
| `getSavedPosition()` | 拿 5 分鐘內存過的位置，沒有就是 `null` |
| `getKnownPosition()` | 進頁面時用：先用存過的；沒有但之前允許過，就自動抓；都沒有就是 `null`。不會跳視窗 |
| `alreadyGranted()` | 使用者之前允許過定位嗎？ |
| `distanceM(緯度1, 經度1, 緯度2, 經度2)` | 兩點的直線距離（公尺，Haversine 公式） |
| `walkMinutes(公尺)` | 步行幾分鐘：距離 ÷ 80 × 1.3，無條件進位 |
| `distanceText(公尺)` | 顯示用的文字：「直線約 350 m · 步行 6 分鐘」 |
| `ERROR_TEXT` | 定位失敗時給使用者看的說明 |

**Demo 可能會被問到的**
- **為什麼排序在瀏覽器做？** 位置是個人隱私。店家座標寫在卡片的 `data-lat`、`data-lng` 上，距離由瀏覽器自己算，伺服器從頭到尾不知道使用者在哪裡。
- **換頁為什麼不用再按一次定位？** 位置暫存在 `sessionStorage`（瀏覽器幫「這個分頁」存的小筆記），5 分鐘內有效，關掉分頁就消失。
- **怎麼跟篩選一起用？** 篩選由伺服器挑好店家，瀏覽器只是把頁面上的卡片換順序，所以同時有效。
- **為什麼要乘 1.3？** 我們算的是直線距離，實際走路會繞路，乘 1.3 是粗略估計，不是真的路線規劃。
- **使用者拒絕定位呢？** 顯示一行提示、退回預設排序，頁面照常運作。

**已知限制**：店家頁最多顯示 20 張卡片（`app.py` 的 `MAX_CARDS`），「離我最近」只排這 20 張。店家共有三百多間，所以「看全部店家」時排第一的**不一定真的最近**；用標籤或關鍵字縮小到 20 間以內才準。

**怎麼測試**：Chrome 按 `F12` → 右上角 ⋮ → More tools → Sensors → Location 選 Other，填清大座標 `24.7961` / `120.9967`。測「拒絕」：點網址列左邊的圖示，把「位置」改成封鎖。
定位只能在 `https` 或本機（`127.0.0.1`）使用；手機用 `http://電腦IP:5000` 連進來會無法定位。

---

## 3. 資料

### 店家資料：Google 試算表
在試算表上改，網站**最多 10 分鐘**後就會更新（程式有快取，避免每次都去讀 Google）。
想馬上看到變化，就把 `python app.py` 關掉再重開。

| 欄位 | 說明 | 範例 |
|---|---|---|
| `shop_id` | 店家編號，**不能重複**，評論靠它對應店家 | `7` |
| `name` | 店名 | `牛肉先生` |
| `tags` | 標籤，多個用分號隔開 | `台式;便當` |
| `price_min` / `price_max` | 價格範圍（元），可以空白 | `100` / `200` |
| `area` / `building` | 區域 / 建築 | `校內` / `風雲樓3F` |
| `address` | 地址（有填就優先顯示） | |
| `hours` | 營業時間，多個時段用分號隔開 | `11:00-14:00;17:00-20:00` |
| `closed_days` | 公休日 | `六,日` |
| `note` | 備註 | `14:00-17:00休息` |
| `lat` / `lon` | 座標（地圖用） | `24.7921` / `120.9948` |
| `place_id` | Google 的店家代號（有填才會顯示 Google 即時資訊） | 用 `tools/find_place_ids.py` 查 |

**定期檢查有沒有倒掉、搬走的店**（例如每學期一次）：
```bash
python tools/check_shop_status.py --limit 10   # 先試 10 間
python tools/check_shop_status.py              # 全部檢查（開始前會說要呼叫 Google 幾次、問你要不要繼續）
```
- 結果在 `shop_status_check.csv`，用 Excel 依「結果」欄篩選：永久歇業、暫時歇業、疑似搬家、找不到（要人工確認）、找到了（附建議的 place_id，可以貼回試算表）
- 工具**不會改試算表**，要刪店、改資料請自己到試算表改（Google 偶爾會判斷錯，例如 place_id 指到同名的別家分店）
- 每查一間店就用一次 Places API 額度；網路斷掉再執行一次會接著查，不會重複用額度
- 看完就刪掉 `shop_status_check.csv`：Google 規定除了 place_id，查到的資料不能長期保存
- 沒有 place_id 的店只能用店名搜尋，比較不準；替還在營業的店補上 place_id，下次檢查才查得到

### 評論：SQLite 資料庫 `data/reviews.db`
資料庫裡有一張 `reviews` 資料表：`id`（評論編號，刪除時用）、`shop_id`、`nickname`、`score`（1～5）、`comment`、`time`。
第一次有人送出評論時會自動建立；每台電腦的 `reviews.db` 是各自的資料，**不會**放上 GitHub。

為什麼評論不放試算表：網站每次讀寫都要連到 Google，比較慢，還有每分鐘的次數上限；
SQLite 就是伺服器上的一個檔案，讀寫只要幾毫秒。店家資料只讀不寫、又需要組員一起編輯，所以留在試算表。

**管理評論**一律用 `tools/reviews_admin.py`（用法見檔案開頭，或 DEPLOY.md 的「管理評論」）：
```bash
python tools/reviews_admin.py list          # 看最新評論和編號
python tools/reviews_admin.py delete 7      # 刪掉不當留言
python tools/reviews_admin.py backup        # 備份
python tools/reviews_admin.py import-csv data/reviews.csv   # 在自己電腦上放兩則範例評論
```

### 使用者回報：SQLite 資料庫 `data/reports.db`
錯誤回報、店家資料有誤、建議新店都存在 `feedback_reports` 資料表（網站啟動時自動建立），用試算表的 `shop_id` 關聯店家。
- 時間存 UTC（`2026-12-14T11:20:00Z`），後台顯示時轉台北時間（`time_utils.py`）
- 不用登入也能回報；不記錄位置和 IP，只存「加鹽雜湊」後的匿名裝置代碼，用來限頻（每小時 5 筆、同店同欄位 24 小時 1 筆）
- 組員在 `/admin/reports` 審核；「已採用」**不會**自動改試算表，要自己去改
- 部署要在 `.env` 加 `ADMIN_USERNAMES`、`REPORT_HASH_SALT`（見 DEPLOY.md）；本機測試步驟見 `docs/report-testing.md`

### 推播通知：`data/users.sqlite3` 的 `push_subscriptions`
好友傳訊息時，就算 app 關著，手機也會跳出「（名字） 傳了訊息給你」，點一下打開那段對話。被邀請進群組、群組發起投票、投票結束時也會通知（做這件事的人自己不會收到）。
- 流程：個人資料頁按「開啟」→ 瀏覽器給一組訂閱資料 → 存進 `push_subscriptions` → 好友傳訊息或群組有事時 `push_service.py` 送到推播服務（Android 是 Google）→ 手機叫醒 `static/sw.js` 顯示通知
- 好友訊息的推播只寫誰傳的，不放訊息內容；同一位好友 2 分鐘內還沒讀，只通知第一則
- 要在 `.env` 設 `VAPID_PUBLIC_KEY`、`VAPID_PRIVATE_KEY`、`VAPID_SUBJECT`（`python tools/make_vapid_keys.py` 產生）；沒設定時這個功能關閉
- 本機測試步驟見 `docs/push-testing.md`

### 加權推薦：分數怎麼算
推薦分數（0～100）= 距離、評價、預算三個「符合度」（0～1）乘上模式權重再加總：
- **距離符合度**：1 − 距離 ÷ 1500 公尺（走路可以接受的距離，超過就是 0）。店家沒座標給 0.5
- **評價符合度**：1～2 則評論用貝氏平均（先假設每家都有 3 則全站平均分的評論），3 則以上直接用這家店自己的平均分
- **沒有評論的店**：不計評價，評價的權重照模式的比例分給距離和預算（沒有位置時就全部給預算）
- **預算符合度**：價格範圍落在預算內的比例；最低價剛好等於預算給 0.5；沒填價格給 0.5
- **沒有使用者位置**：不計距離，評價和預算的權重按比例放大

照「位置只能留在瀏覽器」的規則，伺服器（`recommend.py`、`/api/recommend`）只算評價和預算；
距離、加總、排名、轉盤抽籤（機率 = 分數 2.5 次方的比例）都在瀏覽器（`static/recommend.js`、`static/wheel.js`）。

---

## 4. 常見的修改要改哪裡

| 我想… | 改這裡 |
|---|---|
| 改顏色、字體、按鈕形狀 | `static/style.css`（最上面的 `:root` 是主要顏色） |
| 改某一頁的文字或排版 | `templates/` 裡那一頁的 `.html` |
| 改標籤旁邊的 emoji、Hot 最多幾間、預算上限 | `app.py` 上方的「可自行調整」區 |
| 改步行速度、距離文字、位置保存時間 | `static/geo.js` 最上面的數字和 `distanceText()` |
| 改篩選、抽籤的邏輯 | `app.py` 裡那一頁的函式，或 `utils.py` |
| 改評論的規則（字數上限、防洗版次數） | `review_service.py` |
| 改推薦模式的權重、貝氏平均的 C、幾則評論以上改用直接平均、預算的計分方式 | `recommend.py` 上方的「可自行調整」區 |
| 改轉盤放幾家、2.5 次方權重、走路可接受的距離、店家沒座標時的距離分數 | `static/recommend.js` 上方的數字 |
| 改推薦分數、量尺、轉盤的顏色 | `static/style.css` 最上面的 `--rec-pink`、`--g-distance`、`--g-rating`、`--g-budget` |
| 刪不當留言、備份評論 | `python tools/reviews_admin.py`（不用改程式） |
| 找出已經歇業、搬家的店 | `python tools/check_shop_status.py`（不用改程式，見「3. 資料」） |
| 改「疑似搬家」的距離門檻、連線等待秒數 | `tools/check_shop_status.py` 最上面的設定值 |
| 新增一頁 | 看下面的「新增一頁」 |
| 加 logo、吉祥物圖片 | 建一個 `assets/` 資料夾，放 `logo.png`、`mascot.png`、`panda.png`、`fastest.png`、`sad_panda.png`，會自動顯示（沒有就用文字和 emoji） |

### 新增一頁（例如 `/vote`）
1. 在 `app.py` 加一個函式：
   ```python
   @app.route("/vote")
   def vote():
       return render_template("vote.html", label="Vote")
   ```
2. 新增 `templates/vote.html`：
   ```html
   {% extends "base.html" %}
   {% block content %}
     <div class="card">這裡放內容</div>
   {% endblock %}
   ```
3. 打開 http://127.0.0.1:5000/vote 確認

`{% extends "base.html" %}` 會自動套上頁首、左側滑出導覽選單和樣式，所以只要寫這一頁自己的內容。

### 模板語法速查（Jinja）
| 寫法 | 意思 |
|---|---|
| `{{ shop.name }}` | 把 Python 傳進來的值顯示出來（會自動防止 XSS，不用自己處理） |
| `{% if shop.open %} … {% endif %}` | 條件判斷 |
| `{% for s in shops %} … {% endfor %}` | 迴圈 |
| `{{ url_for('info', q='牛肉') }}` | 產生網址 `/info?q=牛肉`（用函式名稱，不要手寫網址） |
| `{% include "_review_card.html" %}` | 把小零件放進來 |

---

## 5. 一起開發的流程（Git）

```
main（主線：Flask 版）
   └── 你的功能分支，例如 feature-dice-animation
```

> Flask 版已經在 PR #15 併進 `main`，`Branch_flask` 不再使用。
> 舊的 Streamlit 版只留在 `main` 的歷史紀錄裡（commit `a10bf93`），要看的話用 TortoiseGit 的 Show log 找到它。

1. **開始前先 Pull**：右鍵 → TortoiseGit → Pull，拿到組員最新的程式
2. **開一條自己的分支**：右鍵 → TortoiseGit → Create Branch，取一個看得懂的名字（例如 `feature-crowd-report`），勾選「Switch to new branch」
3. 寫程式、執行測試
4. **Commit 前先看 Diff**：在 Commit 視窗雙擊檔案，確認每個改動都是你想要的
5. **Push**，到 GitHub 開 Pull Request 合併回 `main`，請一位組員看過再合併

⚠️ **絕對不要 commit 的檔案**：`.env`、`.streamlit/secrets.toml`、任何 `.json` 金鑰、`place_id_check.csv`、`shop_status_check.csv`。
`.gitignore` 已經擋掉 `.env`、`secrets.toml`、`place_id_check.csv` 和 `shop_status_check.csv`，但 `.json` 金鑰沒有擋，看 Diff 時要留意。

---

## 6. 用 Claude Code 開發

專案裡有 `CLAUDE.md`，Claude Code 每次啟動都會先讀，裡面寫了專案結構和規則（繁中註解、一次只做一件事、改完要測試……）。

**在 VS Code 打開 food-explorer 資料夾，再啟動 Claude Code。**交代工作時講清楚三件事：

1. **要做什麼**：「在骰子頁加上拉霸機動畫」
2. **參考什麼**：「樣式照 static/style.css 現有的 class，邏輯不要改 roll_dice()」
3. **怎樣算完成**：「按 Roll 之後滾輪轉 2 秒，停在抽到的店」

大功能加一句「**先列出計畫，等我確認再寫**」。
看不懂它寫的程式就直接問：「這段在做什麼？用初學者聽得懂的方式解釋」。Demo 的 Q&A 一定會被問。

---

## 7. 遇到問題

| 狀況 | 原因和解法 |
|---|---|
| `ModuleNotFoundError: No module named 'flask'`（或其他套件） | 還沒安裝套件：`pip install -r requirements.txt` |
| `ModuleNotFoundError: No module named 'tomli'` | Python 3.10 需要它，同上，重新安裝套件 |
| 頁面上方出現「目前讀的是本機的 data/restaurants.csv」 | 找不到 `.streamlit/secrets.toml`，跟組員拿一份 |
| 店家資料讀不到 | 試算表要設成「知道連結的任何人都能檢視」 |
| 「暫時讀不到評論：…」 | `data/reviews.db` 讀不到：檢查 `data/` 資料夾有沒有寫入權限，或檔案是不是壞了（用備份覆蓋，見 DEPLOY.md） |
| 自己電腦上看不到網站上的評論 | 正常：每台電腦的 `data/reviews.db` 是各自的，網站上的評論只在伺服器上 |
| 地圖是空白的 | 地圖要連網路載入（Leaflet、OpenStreetMap），確認網路正常；或那間店還沒填 `lat` / `lon` |
| 改了試算表，網站沒變 | 有 10 分鐘快取，重開 `python app.py` 就會馬上更新 |
| 啟動時出現 port 5000 已被使用的錯誤 | 已經有一個 `python app.py` 在跑，先把它關掉 |
| 改了 `style.css`，畫面沒變 | 瀏覽器快取：按 `Ctrl + Shift + R` 強制重新整理 |

---

## 8. 接下來的規劃

1. **部署 + PWA**：放上 https 網址，手機可以「加到主畫面」。步驟寫在 [DEPLOY.md](DEPLOY.md)
2. **視覺打磨**：照 Figma 統一手機版樣式
3. **特殊功能**：~~骰子小遊戲＋加權推薦~~（已完成：轉盤、幫我推薦）、人潮回報＋時段統計、投票房間
4. **打包 APK**：用 PWABuilder

詳細的優先順序與分工在團隊的規劃試算表裡。

---

地圖資料 © OpenStreetMap contributors；Google 即時資訊來源：Google Maps。
