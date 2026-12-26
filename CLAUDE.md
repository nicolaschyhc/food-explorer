# 校園美食探索（food-explorer）

清大（與交大光復校區）周邊的美食探索工具，三人小組專案。
定位：Google Maps 告訴你附近有哪些店，我們幫同學決定今天吃哪一間。

## 目前狀態
- `main` 分支：主線，Flask 版（三個 MVP 頁面：店家資訊、骰子、評分留言）。新功能開分支，PR 合併回 main
- `Branch_flask` 已在 PR #15 併進 main，不再使用
- 接下來：部署成 https 網站 → PWA → 用 PWABuilder 打包 Android APK
- 店家資料：Google 試算表。沒設定試算表網址時讀 data/restaurants.csv（9 間範例）；讀不到試算表（斷網、權限被改）時，用這次開機上次讀到的資料，沒有的話讀 data/restaurants_backup.csv（完整備份）。改完試算表要跑 `python tools/backup_restaurants.py` 更新備份再 commit
- 評論：SQLite 資料庫 data/reviews.db（review_store.py 負責讀寫；刪留言、備份、搬舊資料用 tools/reviews_admin.py）
- 使用者回報：錯誤回報、店家資料回報、建議新店存在 data/reports.db（report_store.py 存取、report_service.py 驗證與限頻）；後台 /admin/reports 只給 .env 的 ADMIN_USERNAMES
- 人潮回報（階段 2）：店家卡片和 /shop/<id> 的「現在人多嗎？」，存在 data/reports.db 的 crowd_reports（匿名、不審核、不收位置）；即時標籤的計算集中在 report_service.crowd_summary()，相關常數在 report_service.py 上方；本機測試步驟見 docs/crowd-testing.md。crowd-demo 指令和 .env 的 CROWD_SKIP_OPEN_CHECK 只能在本機用
- 人潮回報（階段 3）：/info 排序選單的「人少優先」（static/info.js 依卡片的 data-crowd 在瀏覽器排序，只排頁面上已有的卡片）；/shop/<id> 的「熱門時段」統計圖（report_service.crowd_hourly_grid / crowd_hourly_stats / crowd_chart，最近 28 天、平日／週末 × 小時取中位數、每格至少 3 筆、每間店快取 10 分鐘，常數在階段 2 常數下方；平日／週末切換只用 CSS）。crowd-history-demo 指令只能在本機用
- 下一階段（還沒做）：recommend.py 加入人潮因素（要重用 crowd_summary / crowd_labels，不要另寫一套）；等正式站有足夠的人潮回報再做
- 推播通知（Web Push）：好友傳訊息、被邀請進群組、群組發起投票、投票結束時，app 關著也會收到通知（只有一個開關「推播通知」）。push_service.py 負責存訂閱（users.sqlite3 的 push_subscriptions）和送推播：好友訊息在 app.py 的 /api/chat 送出後呼叫 notify_friend_message；群組事件在邀請、發起投票、結束投票成功後呼叫 app.py 的 push_room_event（不推給做這件事的人自己，群組資料由 room_service.push_info 提供）；開關在個人資料頁（static/push.js），手機收到後由 static/sw.js 的 push、notificationclick 顯示和開啟對話。好友訊息的推播只寫誰傳的、不放訊息內容，同一位好友 2 分鐘內未讀只通知一次；群組通知的句子和 🔔 通知列表相同（room_service.notification_text）。金鑰是 .env 的 VAPID_PUBLIC_KEY、VAPID_PRIVATE_KEY、VAPID_SUBJECT（tools/make_vapid_keys.py 產生，只產生一次，換掉後大家要重新開啟；私鑰不能 commit），沒設定時整個功能關閉。測試步驟見 docs/push-testing.md
- 通知鈴鐺：base.html 在登入後每一頁的頁首右上角放鈴鐺和通知列表（_notifications.html、static/notifications.js），「‹ 返回」窄頁首的頁面（群組對話、發起投票）沒有；個別頁面不要再自己放，會出現兩個
- 時間：一律用 time_utils.py（存 UTC、顯示和判斷營業時段用台北時間），不要直接寫 datetime.now()
- 加權推薦：店家資訊頁「✨ 幫我推薦」、骰子頁「🎡 轉盤」（伺服器算評價、預算符合度：recommend.py；瀏覽器算距離、排名、抽籤：static/recommend.js、static/wheel.js；四個模式的權重在 recommend.py 上方）
- 多國語言（繁中／英文）：計畫在 docs/i18n-plan.md，階段 0（基礎、語言切換）、1（外框、首頁）、2（店家相關頁面，除了店名、地址、建築名稱都有英文）、3（帳號、好友、聊天、群組投票、通知）、4（回報頁、離線頁）已完成；後台 /admin/reports 決定不翻。離線頁 offline.html 故意中英並列（service worker 存下來後不會跟著語言切換）。規則見下方「多國語言」

## 檔案結構（Flask 版）
- app.py：路由（網址 → 函式 → 模板）
- config.py：讀設定與金鑰（先找 .env，再找 .streamlit/secrets.toml）
- utils.py：讀店家資料、營業時間、標籤、價格等共用函式
- review_service.py：搜尋、評論驗證、防洗版（不含畫面程式）
- review_store.py：評論的儲存層（SQLite）
- report_service.py、report_store.py：使用者回報和人潮回報的規則和儲存層（SQLite，data/reports.db）
- time_utils.py：時區工具（UTC ↔ Asia/Taipei）
- i18n.py：多國語言的翻譯（讀 translations/*.json、從 cookie lang 讀語言、t() 翻譯）；translations/en.json 是英文翻譯（中文原文 → 英文）
- recommend.py：加權推薦裡不需要位置的部分（評價、預算符合度、模式權重），不含畫面
- places_api.py：Google Places API 即時資訊
- push_service.py：推播通知的訂閱和送出（只接受已知推播服務的網址，避免伺服器被拿去連內部網址）；群組通知的句子和網址在檔案下方的 ROOM_EVENTS
- chat_service.py：好友對話（點選式訊息）的邏輯；訊息選項、表情列表在檔案上方，「??:?? 可以嗎？」用時間軸自選（代號 time_HHMM，設定是 TIME_ 開頭的常數），宿舍／系館選單（代號 dorm_名稱、dept_名稱，名單 DORMS、DEPT_BUILDINGS），每句標 COMPACT／FULL（選單可切換精簡／完整），LINK_MESSAGES 帶連結、ASK_MESSAGES 會讓對方回答（「要揪其他人嗎？」回答「要！」後可從自己的好友選人邀請，不用 username 搜尋），資料存 users.sqlite3 的 friend_messages，只保留 30 天
- templates/：HTML 模板（base.html 共用外框，_map.html 共用地圖，_review_card.html 評論卡片，_chat_dialog.html 好友對話框，_crowd.html 人潮標籤與回報按鈕，_notifications.html 通知鈴鐺與通知列表，由 base.html 放進每一頁）
- static/style.css：全站樣式
- static/geo.js：定位與距離的共用工具（window.FoodGeo），base.html 每頁都會載入
- static/info.js：/info 的定位按鈕和「離我最近」排序
- static/recommend.js：推薦分數的瀏覽器計算（window.FoodRec：距離符合度、加總、排名、轉盤權重）和「幫我推薦」按鈕
- static/wheel.js：/dice 的轉盤（畫轉盤、動畫、抽籤）
- static/map3d.js：/map 的 3D 地圖（MapLibre）；static/map.js 是其他頁面的 Leaflet 小地圖，兩者無關
- static/crowd.js：人潮回報按鈕（fetch 送到 /api/crowd/...，用事件委派，「幫我推薦」的卡片也能按）；只有 /info 和 /shop 載入
- static/chat.js：好友列表的對話框（上拉選單送訊息、每 5 秒抓新訊息）；訊息一律用 textContent 顯示
- static/push.js：個人資料頁的「推播通知」開關（要權限、訂閱、把訂閱資料送到 /api/push/subscribe）
- static/notifications.js：通知鈴鐺和通知列表（跟 /api/notifications 要資料）
- static/sw.js：service worker（快取、離線頁面、顯示推播通知）
- static/i18n.js：JS 用的翻譯函式 window.t()（字典是 base.html 放的 window.I18N），比其他 JS 先載入
- tools/：工具腳本（reviews_admin.py 管理評論和回報資料庫，含人潮回報的 crowd-delete、crowd-demo、crowd-history-demo、crowd-clear-demo；i18n_check.py 列出還沒翻譯的中文；make_vapid_keys.py 產生推播用的金鑰；check_shop_status.py 用 Google 檢查試算表的店有沒有歇業、搬家，只輸出 shop_status_check.csv、不改試算表；backup_restaurants.py 把試算表下載成 data/restaurants_backup.csv；其他是一次性工具）
- docs/：測試步驟文件（report-testing.md 回報系統、crowd-testing.md 人潮回報，含階段 3；push-testing.md 推播通知）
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
- 人潮回報也一樣：/api/crowd/... 不收座標，也不做「到店才能回報」的驗證
- 加權推薦和轉盤也照這些規則：/api/recommend、/api/recommend/cards 不收位置，距離、排名、抽籤都在 static/recommend.js（FoodRec）
- 已知限制：/info 只送出前 MAX_CARDS（20）張卡片，「離我最近」只排這些；試算表有三百多間店（data/restaurants.csv 只有 9 間，不要用它判斷店家數量）
- 改了 static/ 的檔案，把 static/sw.js 的 VERSION 加 1，不然手機可能先看到舊版

## 多國語言（改到介面文字前先看）
- 介面文字用中文原文當鑰匙：模板寫 {{ _('找店家') }}，JS 寫 t('找店家')，英文寫進 translations/en.json；找不到翻譯就顯示中文
- 有變數的句子用佔位符：_('{n} 間店', n=count)、t('{n} 間店', { n: count })，不要把變數拼進要翻譯的字串
- 清單（例如類別標籤）在模板用 | map("t") 翻譯；句子中間要放 HTML 元素，用 {% set %}...{% endset %} 包起來再當佔位符傳進 _()
- 英文分單複數的句子：佔位符叫 {n}，en.json 寫 {"one": ..., "other": ...}；同一個中文不同意思：鑰匙寫「中文|說明」（例如 評分|表單欄位）
- JS 檔裡不要把變數取名叫 t（會蓋掉翻譯函式）
- 預設一律繁中（不看瀏覽器語言）；語言存在 cookie lang，切換用 /lang/<代碼>?next=...，next 只能是站內路徑（i18n.safe_next_url）
- Python 給使用者看的句子：產生的地方用 i18n.t('…{n}…', n=…)；不在網頁請求裡時回傳中文
- 有快取的資料不能存翻譯後的句子：快取存中文，顯示前才翻（例如 report_service.crowd_display）；Google 即時資訊的快取依語言分開
- 資料庫也一樣不存翻譯後的句子：聊天訊息存代號、讀出來時才翻（chat_service._message_dict）；通知讀取時才組句子（room_service.notification_text）
- 給程式判斷用的值（標籤、篩選條件、資料庫代號）維持中文，只翻顯示的文字
- 不翻譯：店家名稱、地址、建築名稱（試算表資料）和使用者寫的內容；備註用 utils.note_text 逐句翻、區域用 utils.location_label 翻
- 英文照 docs/i18n-plan.md 第三節的對照表；改完跑 python tools/i18n_check.py 檔名 檢查有沒有漏掉
- 改了 translations/*.json 要重新啟動 python app.py 才會生效（啟動時只讀一次）

## 規則
- 我們是程式初學者：註解用繁體中文，寫到初學者看得懂；用到新觀念時，用一兩句話說明
- 一次只做被交代的那個功能，不要順便重構或修改其他檔案
- 邏輯（資料處理、計算）和畫面分開：邏輯放 .py 函式，不要混進 st.xxx 或 HTML 模板
- 改完要實際執行一次，確認沒有錯誤
- 完成後列出：改了哪些檔案、每個檔案改了什麼、要怎麼測試
- 大功能（會動到資料庫、多個頁面的）先列出計畫，等確認後再寫
- 資料庫的 SQL 一律用 ? 佔位符傳值，不要用 f-string 把使用者輸入拼進 SQL
- 不要 commit 或印出 .env、.streamlit/secrets.toml、服務帳戶金鑰等機密檔案的內容，也不要 commit data/reviews.db、data/reports.db、data/users.sqlite3
- 不要自己 commit、push 或切換分支，除非被明確要求

## 帳號與好友（改到登入、註冊、好友功能前先看）
- 帳號邏輯都在 auth_service.py，資料存在 users 資料表（不含畫面和路由）
- username（使用者名稱）：登入用的帳號，全站唯一、不分大小寫，2 到 20 字、不可有空白。不要公開顯示給其他使用者
- display_name（顯示名稱）：給別人看的名字，可以重複，不可空白。評論、好友列表都顯示這個
- friend_code：6 碼英數字，每人唯一，註冊時自動產生。加好友一律用這個代碼，不要用顯示名稱（會重名）
- 登入用 username + 密碼驗證，不會用到 display_name
- 密碼至少 8 碼，須包含英文字母與數字
