# NTHU EAT：校園美食探索

幫清大（與交大光復校區）的同學決定「今天吃什麼」的網站。
**Google Maps 告訴你附近有哪些店，我們幫你決定吃哪一間。**

目前有三個功能：

| 功能 | 網址 | 做什麼 |
|---|---|---|
| 店家資訊 | `/info` | 搜尋、標籤篩選、預算、只看營業中、Hot 熱門店家、地圖、✨ 幫我推薦 |
| 吃什麼骰子 | `/dice` | 選類別和預算，隨機抽一間（Roll）或轉加權轉盤 |
| 評分留言 | `/review` | 幫店家打分數、留言，看最新評論 |

技術：**Python + Flask**（後端）、**HTML / CSS / JavaScript**（畫面）、**Google 試算表**（店家資料）、**SQLite**（評論）。

---

## 1. 第一次跑起來（10 分鐘）

### 需要先安裝
- **Python 3.10 以上**：在終端機輸入 `python --version` 確認
- **Git + TortoiseGit**：拿程式碼、上傳修改用

### 步驟（Windows PowerShell）
```powershell
# 1. 進到專案資料夾
cd 你的路徑\food-explorer

# 2. 切到 Flask 版的分支（用 TortoiseGit：右鍵 → TortoiseGit → Switch/Checkout → Branch_flask）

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

### 評論資料庫
評論存在 `data/reviews.db`，**第一次有人送出評論時會自動建立**，不用另外設定。
每個人電腦上的 `reviews.db` 是各自的測試資料，跟網站上的不一樣，也**不會**放上 GitHub。
想在自己電腦上看到一些評論，可以把範例 CSV 搬進去：`python tools/reviews_admin.py import-csv data/reviews.csv`

---

## 2. 檔案在做什麼

```
food-explorer/
├── app.py              ← 主程式：「哪個網址 → 執行哪個函式 → 用哪個模板顯示」
├── config.py           ← 讀設定和金鑰（先找 .env，再找 .streamlit/secrets.toml）
├── utils.py            ← 共用函式：讀店家資料、判斷營業中、標籤、價格、地圖座標
├── review_service.py   ← 評論的規則：檢查格式、防洗版、搜尋
├── review_store.py     ← 評論存在哪裡：SQLite 資料庫 data/reviews.db
├── recommend.py        ← 加權推薦：距離、評價、預算 → 推薦分數；加權轉盤抽籤
├── places_api.py       ← 查 Google Places 的即時營業狀態、評分
├── templates/          ← HTML 模板（畫面的「結構」）
│   ├── base.html           每一頁共用的外框：頁首、底部導覽列
│   ├── home.html           首頁
│   ├── info.html           店家資訊
│   ├── shop.html           單一店家頁（Google 即時資訊＋評論）
│   ├── dice.html           骰子
│   ├── review.html         評分留言
│   ├── message.html        錯誤或提示訊息
│   ├── offline.html        沒有網路時顯示的頁面
│   ├── _map.html           共用的地圖（底線開頭 = 給別的模板引用的小零件）
│   ├── _review_card.html   共用的評論卡片
│   ├── _rec_score.html     推薦分數（桃紅大字＋距離、評價、預算三條量尺）
│   ├── _mode_picker.html   推薦模式四顆按鈕（平衡／趕時間／想吃好的／月底省錢）
│   ├── _rec_panel.html     店家資訊頁的「幫我推薦」區塊
│   └── _dice_result.html   骰子結果卡片（Roll 和轉盤共用）
├── static/
│   ├── style.css       ← 全站樣式（畫面的「外觀」：顏色、大小、排版）
│   ├── manifest.webmanifest  ← PWA：app 名稱、圖示、顏色
│   ├── sw.js           ← PWA：service worker（快取、離線頁面）
│   ├── recommend.js    ← 「幫我推薦」按鈕：定位 → 跟 Flask 要推薦結果
│   ├── wheel.js        ← 加權轉盤：畫轉盤、轉動動畫
│   └── icons/          ← app 圖示
├── tools/
│   ├── reviews_admin.py ← 管理評論資料庫：看評論、刪留言、備份、匯出、搬舊資料
│   └── …               ← 一次性工具（補 place_id、從 OpenStreetMap 找店家），用法寫在檔案開頭
├── tests/              ← 自動測試：python -m unittest discover tests -v
├── data/               ← 離線測試用的範例資料；reviews.db（評論資料庫，不在 GitHub 上）
├── requirements.txt    ← 需要安裝的套件清單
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

送出一則評論的流程：

```
review.html 的表單 POST 到 /review
   ↓
app.py 的 review() 讀出表單內容
   ↓
review_service.add_comment()：防洗版 → 店家存在嗎 → 暱稱、評論、分數格式對嗎
   ↓
review_store.save_review()：INSERT 一列到 data/reviews.db 的 reviews 資料表
   ↓
redirect 回 /review?view=店家id，重新讀評論顯示出來
```

**記住這個分工：** 計算放 `.py`，畫面放 `templates/`，樣式放 `static/style.css`。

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

### 評論：SQLite 資料庫 `data/reviews.db`
資料庫裡有一張 `reviews` 資料表：

| 欄位 | 說明 |
|---|---|
| `id` | 評論編號，資料庫自動產生，刪除時用 |
| `shop_id` | 哪一家店（對應店家試算表的 `shop_id`） |
| `nickname` | 暱稱 |
| `score` | 1～5 分 |
| `comment` | 評論內容 |
| `time` | 送出時間（台灣時間，例如 `2026-12-03 13:47`） |

為什麼評論不放試算表：網站每次讀寫都要連到 Google，比較慢，還有每分鐘的次數上限；
SQLite 就是伺服器上的一個檔案，讀寫只要幾毫秒，之後的人潮回報、投票等功能也能放在同一個資料庫。
店家資料只讀不寫、又需要組員一起編輯，所以留在試算表。

**管理評論**一律用 `tools/reviews_admin.py`（用法見檔案開頭，或 DEPLOY.md 的「管理評論」）：
```bash
python tools/reviews_admin.py list          # 看最新評論和編號
python tools/reviews_admin.py delete 7      # 刪掉不當留言
python tools/reviews_admin.py backup        # 備份
```

---

## 4. 常見的修改要改哪裡

| 我想… | 改這裡 |
|---|---|
| 改顏色、字體、按鈕形狀 | `static/style.css`（最上面的 `:root` 是主要顏色） |
| 改某一頁的文字或排版 | `templates/` 裡那一頁的 `.html` |
| 改標籤旁邊的 emoji、Hot 最多幾間、預算上限 | `app.py` 上方的「可自行調整」區 |
| 改篩選、抽籤、排序的邏輯 | `app.py` 裡那一頁的函式，或 `utils.py` |
| 改評論的規則（字數上限、防洗版次數） | `review_service.py` |
| 改推薦模式的權重、轉盤放幾家、貝氏平均的 C | `recommend.py` 上方的「可自行調整」區（改完跑 `python -m unittest discover tests -v`） |
| 改推薦分數、量尺、轉盤的顏色 | `static/style.css` 最上面的 `--rec-pink`、`--g-distance`、`--g-rating`、`--g-budget` |
| 改評論怎麼存、資料表長什麼樣子 | `review_store.py`（改完跑 `python -m unittest discover tests -v`） |
| 刪不當留言、備份評論 | `python tools/reviews_admin.py`（不用改程式） |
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

`{% extends "base.html" %}` 會自動套上頁首、底部導覽列和樣式，所以只要寫這一頁自己的內容。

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
main（舊的 Streamlit 版）
Branch_flask（現在的主線）
   └── 你的功能分支，例如 feature-dice-animation
```

1. **開始前先 Pull**：右鍵 → TortoiseGit → Pull，拿到組員最新的程式
2. **開一條自己的分支**：右鍵 → TortoiseGit → Create Branch，取一個看得懂的名字（例如 `feature-crowd-report`），勾選「Switch to new branch」
3. 寫程式、執行測試
4. **Commit 前先看 Diff**：在 Commit 視窗雙擊檔案，確認每個改動都是你想要的
5. **Push**，到 GitHub 開 Pull Request 合併回 `Branch_flask`，請一位組員看過再合併

⚠️ **絕對不要 commit 的檔案**：`.env`、`.streamlit/secrets.toml`、任何 `.json` 金鑰、`place_id_check.csv`、`data/reviews.db`、`data/backups/`。
`.gitignore` 要擋掉 `.env`、`secrets.toml`、`place_id_check.csv`、`data/*.db`、`data/backups/`；`.json` 金鑰沒有擋，看 Diff 時要留意。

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
| 送出評論出現「目前無法儲存評論」 | 資料庫被鎖住超過 10 秒，或硬碟滿了（PythonAnywhere 免費帳號 512 MB） |
| 自己電腦上看不到網站上的評論 | 正常：每台電腦的 `data/reviews.db` 是各自的，網站上的評論只在伺服器上 |
| 地圖是空白的 | 地圖要連網路載入（Leaflet、OpenStreetMap），確認網路正常；或那間店還沒填 `lat` / `lon` |
| 改了試算表，網站沒變 | 有 10 分鐘快取，重開 `python app.py` 就會馬上更新 |
| 啟動時出現 port 5000 已被使用的錯誤 | 已經有一個 `python app.py` 在跑，先把它關掉 |
| 改了 `style.css`，畫面沒變 | 瀏覽器快取：按 `Ctrl + Shift + R` 強制重新整理 |

---

## 8. 接下來的規劃

1. **部署 + PWA**：放上 https 網址，手機可以「加到主畫面」。步驟寫在 [DEPLOY.md](DEPLOY.md)
2. **視覺打磨**：照 Figma 統一手機版樣式
3. **特殊功能**：骰子小遊戲＋加權推薦、人潮回報＋時段統計、投票房間
4. **打包 APK**：用 PWABuilder

詳細的優先順序與分工在團隊的規劃試算表裡。

---

地圖資料 © OpenStreetMap contributors；Google 即時資訊來源：Google Maps。
