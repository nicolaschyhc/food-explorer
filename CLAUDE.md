# 校園美食探索（food-explorer）

清大（與交大光復校區）周邊的美食探索工具，三人小組專案。
定位：Google Maps 告訴你附近有哪些店，我們幫同學決定今天吃哪一間。

## 目前狀態
- `main` 分支：Streamlit 版（正在使用）
- `flask` 分支：Flask 版（轉換中），之後部署成 https 網站 → PWA → 用 PWABuilder 打包 Android APK
- 店家資料：Google 試算表（本機備用：data/restaurants.csv）
- 評論：review_store.py（有 Google 服務帳戶就存試算表，沒有就存本機 CSV）

## 檔案結構（Streamlit 版）
- app.py：入口，設定頁面清單
- home.py、app_pages/（info.py 店家資訊、dice.py 骰子、review.py 評分留言）：各頁面
- ui.py：全站共用外觀（樣式、頁首、導覽列、評論卡片）
- utils.py：讀資料、營業時間、標籤、價格等共用函式
- review_service.py：搜尋、評論驗證、防洗版（不含畫面程式）
- review_store.py：評論的儲存層
- places_api.py：Google Places API 即時資訊
- tools/：一次性工具腳本

## Flask 版的結構
- app.py：路由（網址 → 函式 → 模板）
- templates/：HTML 模板（base.html 共用外框，_map.html 共用地圖）
- static/：CSS、JS
- 設定與金鑰放 .env（範本是 .env.example）

## 執行
- Streamlit 版：`streamlit run app.py`
- Flask 版：`pip install -r requirements.txt` 後 `python app.py`，打開 http://127.0.0.1:5000

## 規則
- 我們是程式初學者：註解用繁體中文，寫到初學者看得懂；用到新觀念時，用一兩句話說明
- 一次只做被交代的那個功能，不要順便重構或修改其他檔案
- 邏輯（資料處理、計算）和畫面分開：邏輯放 .py 函式，不要混進 st.xxx 或 HTML 模板
- 改完要實際執行一次，確認沒有錯誤
- 完成後列出：改了哪些檔案、每個檔案改了什麼、要怎麼測試
- 大功能（會動到資料庫、多個頁面的）先列出計畫，等確認後再寫
- 不要 commit 或印出 .env、.streamlit/secrets.toml、服務帳戶金鑰等機密檔案的內容
- 不要自己 commit、push 或切換分支，除非被明確要求
