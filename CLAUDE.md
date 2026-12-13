# 校園美食探索（food-explorer）

清大（與交大光復校區）周邊的美食探索工具，三人小組專案。
定位：Google Maps 告訴你附近有哪些店，我們幫同學決定今天吃哪一間。

## 目前狀態
- `main` 分支：主線，Flask 版（店家資訊、3D 校園地圖、骰子／加權轉盤、評分留言、登入註冊）。新功能開分支，PR 合併回 main
- 已合併：PR #17 登入註冊、PR #18 3D 地圖與共用定位 geo.js、PR #19 評論改 SQLite＋加權推薦與轉盤
- `Branch_flask` 已在 PR #15 併進 main，不再使用
- 接下來：部署成 https 網站 → PWA → 用 PWABuilder 打包 Android APK
- 店家資料：Google 試算表（本機備用：data/restaurants.csv）
- 評論：SQLite 資料庫 data/reviews.db（review_store.py 負責讀寫；刪留言、備份、搬舊資料用 tools/reviews_admin.py）
  - 以前的評論在 Google 試算表，要執行一次 `python tools/reviews_admin.py import-sheet` 才會搬進資料庫（可重複執行，重複的會略過）
  - 每台電腦的 reviews.db 各自獨立、不會同步；網站上的評論只在部署的伺服器上。本機看不到別人的評論是正常的
- 帳號：/register 註冊、/login 登入、/logout 登出（auth_service.py；帳號存在 SQLite 資料庫 data/users.sqlite3，跟評論的 reviews.db 是不同檔案）
  - 登入狀態存在 Flask session（簽章 Cookie，需要 SECRET_KEY）；`g.current_user` 是目前登入的人，沒登入是 None
  - 不登入也能用所有功能；評論目前還沒跟帳號綁在一起（暱稱由使用者自己填）
- 加權推薦：店家資訊頁「✨ 幫我推薦」、骰子頁「🎡 加權轉盤」（伺服器算評價、預算符合度：recommend.py；瀏覽器算距離、排名、抽籤：static/recommend.js、static/wheel.js；四個模式的權重在 recommend.py 上方）

## 檔案結構（Flask 版）
- app.py：路由（網址 → 函式 → 模板）
- config.py：讀設定與金鑰（先找 .env，再找 .streamlit/secrets.toml）
- utils.py：讀店家資料、營業時間、標籤、價格等共用函式
- review_service.py：搜尋、評論驗證、防洗版（不含畫面程式）
- review_store.py：評論的儲存層（SQLite）
- auth_service.py：帳號資料庫、密碼雜湊、註冊與登入驗證（不含畫面）
- recommend.py：加權推薦裡不需要位置的部分（評價、預算符合度、模式權重），不含畫面
- places_api.py：Google Places API 即時資訊
- check_cloud.py：舊的「評論存試算表」設定檢查工具，評論改成 SQLite 後已用不到（需要 streamlit，requirements.txt 沒有）
- templates/：HTML 模板（base.html 共用外框，_map.html 共用地圖，_review_card.html 評論卡片，_shop_cards.html 店家卡片，_rec_*.html、_mode_picker.html、_dice_result.html 是推薦和轉盤的小零件，login.html、register.html 登入註冊）
- static/style.css：全站樣式
- static/geo.js：定位與距離的共用工具（window.FoodGeo），base.html 每頁都會載入
- static/info.js：/info 的定位按鈕和「離我最近」排序
- static/recommend.js：推薦分數的瀏覽器計算（window.FoodRec：距離符合度、加總、排名、轉盤權重）和「幫我推薦」按鈕
- static/wheel.js：/dice 的加權轉盤（畫轉盤、動畫、抽籤）
- static/auth.js：登入註冊表單的互動（顯示密碼、送出狀態）
- static/map3d.js：/map 的 3D 地圖（MapLibre）；static/map.js 是其他頁面的 Leaflet 小地圖，兩者無關
- static/sw.js：service worker（快取、離線頁面）
- tools/：工具腳本（reviews_admin.py 管理評論資料庫，其他是一次性工具）
- tests/：自動測試（`python -m unittest discover -s tests`）
- .streamlit/secrets.toml：金鑰（Flask 版也會讀，不要刪、不要 commit）

## 執行
- `pip install -r requirements.txt` 後 `python app.py`，打開 http://127.0.0.1:5000
- 舊的 Streamlit 版只留在 main 的歷史紀錄（commit a10bf93），用 `streamlit run app.py` 執行

## 定位與距離（改到相關功能前先看）
- 使用者位置只能留在瀏覽器：不能放進網址、傳給伺服器或存進試算表。距離和排序都在 JS 做，不要加回接收位置的路由（舊的 /info/nearby 就是因此刪掉的）
- 定位、距離、步行時間、距離文字一律呼叫 window.FoodGeo，不要在別的檔案重寫公式或常數。進頁面時用 getKnownPosition()（不跳詢問視窗），使用者按按鈕才用 getPosition()
- FoodGeo 的位置是 { lat, lon }；店家卡片的屬性是 data-lat、data-lng。沒有座標的店沒有這兩個屬性，要排最後、不顯示距離
- 定位失敗或被拒絕時，頁面要能照常使用
- 加權推薦和轉盤也照這些規則：/api/recommend、/api/recommend/cards 不收位置，距離、排名、抽籤都在 static/recommend.js（FoodRec）
- 已知限制：/info 只送出前 MAX_CARDS（20）張卡片，「離我最近」只排這些；試算表有三百多間店（data/restaurants.csv 只有 9 間，不要用它判斷店家數量）
- 改了 static/ 的檔案，把 static/sw.js 的 VERSION 加 1，不然手機可能先看到舊版

## 規則
- 我們是程式初學者：註解用繁體中文，寫到初學者看得懂；用到新觀念時，用一兩句話說明
- 一次只做被交代的那個功能，不要順便重構或修改其他檔案
- 邏輯（資料處理、計算）和畫面分開：邏輯放 .py 函式，不要混進 st.xxx 或 HTML 模板
- 改完要實際執行一次，確認沒有錯誤
- 完成後列出：改了哪些檔案、每個檔案改了什麼、要怎麼測試
- 大功能（會動到資料庫、多個頁面的）先列出計畫，等確認後再寫
- 資料庫的 SQL 一律用 ? 佔位符傳值，不要用 f-string 把使用者輸入拼進 SQL
- 新增跟帳號有關的 POST 表單時，照 login.html 的寫法放 csrf_token 隱藏欄位，路由裡用 valid_csrf_token() 檢查（目前登入、註冊、登出有；評論表單沒有）
- 密碼只存雜湊（auth_service.py 用 werkzeug 的 generate_password_hash），不要存明碼、不要印出來
- 不要 commit 或印出 .env、.streamlit/secrets.toml、服務帳戶金鑰等機密檔案的內容，也不要 commit data/reviews.db、data/users.sqlite3
- 不要自己 commit、push 或切換分支，除非被明確要求
