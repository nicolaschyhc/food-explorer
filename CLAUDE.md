# 校園美食探索（food-explorer）

清大（與交大光復校區）周邊的美食探索工具，三人小組專案。
定位：Google Maps 告訴你附近有哪些店，我們幫同學決定今天吃哪一間。

## 目前狀態
- `main` 分支：Streamlit 版（舊版）
- `Branch_flask` 分支：Flask 版，三個 MVP 頁面（店家資訊、骰子、評分留言）都已轉完
- 接下來：部署成 https 網站 → PWA → 用 PWABuilder 打包 Android APK
- 店家資料：Google 試算表（本機備用：data/restaurants.csv）
- 評論：SQLite 資料庫 data/reviews.db（review_store.py 負責讀寫；刪留言、備份、搬舊資料用 tools/reviews_admin.py）
- 加權推薦：店家資訊頁「幫我推薦」、骰子頁「加權轉盤」（recommend.py；四個模式的權重在檔案上方）

## 檔案結構（Flask 版）
- app.py：路由（網址 → 函式 → 模板）
- config.py：讀設定與金鑰（先找 .env，再找 .streamlit/secrets.toml）
- utils.py：讀店家資料、營業時間、標籤、價格等共用函式（裡面舊的 load_reviews / save_review 是 CSV 版，已經沒有人使用）
- review_service.py：搜尋、評論驗證、防洗版（不含畫面程式）
- review_store.py：評論的儲存層（SQLite）
- recommend.py：加權推薦分數、加權轉盤抽籤（只有計算，不含畫面）
- places_api.py：Google Places API 即時資訊
- templates/：HTML 模板（base.html 共用外框，_map.html 共用地圖，_review_card.html 評論卡片）
- static/style.css：全站樣式
- tools/：工具腳本（reviews_admin.py 管理評論資料庫，其他是一次性工具）
- tests/：自動測試（`python -m unittest discover tests -v`）
- .streamlit/secrets.toml：金鑰（Flask 版也會讀，不要刪、不要 commit）

## 執行
- `pip install -r requirements.txt` 後 `python app.py`，打開 http://127.0.0.1:5000
- 舊的 Streamlit 版要切回 main 分支，用 `streamlit run app.py`

## 規則
- 我們是程式初學者：註解用繁體中文，寫到初學者看得懂；用到新觀念時，用一兩句話說明
- 一次只做被交代的那個功能，不要順便重構或修改其他檔案
- 邏輯（資料處理、計算）和畫面分開：邏輯放 .py 函式，不要混進 st.xxx 或 HTML 模板
- 改完要實際執行一次，確認沒有錯誤
- 完成後列出：改了哪些檔案、每個檔案改了什麼、要怎麼測試
- 大功能（會動到資料庫、多個頁面的）先列出計畫，等確認後再寫
- 資料庫的 SQL 一律用 ? 佔位符傳值，不要用 f-string 把使用者輸入拼進 SQL
- 不要 commit 或印出 .env、.streamlit/secrets.toml、服務帳戶金鑰等機密檔案的內容，也不要 commit data/reviews.db
- 不要自己 commit、push 或切換分支，除非被明確要求
