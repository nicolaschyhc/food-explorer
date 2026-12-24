# NTHU EAT 多國語言（繁中／英文）計畫

最後更新：2026-12-24
給 Claude Code 和組員看的計畫。大功能，照 `CLAUDE.md` 的規則：每個階段先列計畫、確認後再寫。

## 一、已決定的事

| 項目 | 決定 |
|---|---|
| 語言 | 繁體中文（預設）＋英文；之後要加語言，只要多一個翻譯檔 |
| 預設語言 | 一律繁中，不看瀏覽器語言；使用者自己切換後記住選擇 |
| 切換位置 | 側邊欄的「語言 Language」、個人資料頁的「語言 Language」列（設計圖 06、14 已有） |
| 不翻譯 | 店家名稱、地址、建築名稱（試算表資料；建築等確認學校官方英文名後再補）；使用者寫的內容（評論、暱稱、顯示名稱、房間名稱、投票標題與選項） |
| 要翻譯 | 介面文字、按鈕、錯誤訊息、JS 產生的文字、好友對話的點選式訊息、店家類別標籤（14 個）、區域（3 個）、備註（大多是固定句子，用「；」切開逐句翻）、價格、營業時間與公休日、人潮文字、推薦理由；Google 即時資訊改用英文向 Google 查 |
| 時程 | demo 當天會有外國人，demo 前做階段 0＋1＋2（除了店名、地址、建築，店家相關頁面都要有英文）；階段 2 做完後決定階段 3 也在 demo 前做 |

## 二、做法：用中文原文當「鑰匙」的翻譯字典

不用另外裝套件，適合我們的規模，PythonAnywhere 也不用多裝東西。

- **翻譯檔** `translations/en.json`：左邊是中文原文，右邊是英文
  ```json
  {
    "找店家": "Explore",
    "只看營業中": "Open now",
    "{n} 間店": "{n} places"
  }
  ```
- **找不到翻譯就顯示中文**：還沒翻到的頁面會照舊顯示中文，不會壞掉，所以可以一頁一頁慢慢做。
- **模板**：把中文包起來 `{{ _('找店家') }}`。有變數的句子用 `{n}` 這種佔位符：`{{ _('{n} 間店', n=count) }}`。
  - 一整個清單（例如類別標籤）用篩選器：`{{ shop.tags | map("t") | join(_("、")) }}`
  - 句子中間要放 HTML 元素時，先用 `{% set amount %}<output>…</output>{% endset %}` 包起來再傳進去：`{{ _('預算 {amount} 元內', amount=amount) }}`（HTML 會保留，句子本身照樣跳脫）
- **單複數**：英文要分「1 review／2 reviews」的句子，佔位符一定要叫 `{n}`，翻譯寫成 `{"one": "{n} review", "other": "{n} reviews"}`（Python 和 JS 都支援）
- **同一個中文、不同意思**：鑰匙寫成「中文|說明」，例如表單的 `_('評分|表單欄位')` → Rating（導覽列的「評分」是 Reviews）；沒有翻譯時只顯示「|」前面的字，中文畫面不變
- **JS**：`base.html` 把翻譯字典放到 `window.I18N`，JS 裡用 `t('找店家')`；中文模式時字典是空的，直接顯示原文。
- **Python 產生的文字**（階段 2 起）：要給使用者看的句子，產生的地方就用 `i18n.t('…{n}…', n=…)`（不在網頁請求裡時 `t()` 回傳中文，所以測試和工具腳本照舊是中文）。有變數的句子一定要用佔位符，不能用 `+` 或 f-string 拼。
  - **有快取的資料不能存翻譯後的句子**，不然 A 用英文看完，B 用中文看到的也是英文。做法：快取存中文或數字，拿出來要顯示時才翻（例如人潮標籤的 `report_service.crowd_display`）；Google 即時資訊的快取依語言分開存。
  - 給程式判斷用的值（標籤、篩選條件、資料庫存的代號）維持中文，只翻顯示的文字。

### 要新增的檔案

| 檔案 | 內容 |
|---|---|
| `i18n.py` | 讀 `translations/*.json`（啟動時讀一次）、`get_lang()`（從 cookie 讀，只接受 `zh-Hant`、`en`，其他一律繁中）、`t(text, **kwargs)`（翻譯＋填入佔位符，找不到就回原文） |
| `translations/en.json` | 英文翻譯 |
| `static/i18n.js` | `window.t()`，要比其他 JS 先載入 |
| `tools/i18n_check.py` | 列出模板和 JS 裡還沒包起來、或包了但 `en.json` 沒翻譯的中文，方便追進度；專案根目錄的 `.py` 只檢查 `t()` 包起來的句子有沒有翻譯 |
| `tests/test_i18n.py` | `en.json` 是正確的 JSON；`t()` 的翻譯、找不到時退回中文、佔位符；切換語言的路由 |

### 要修改的地方

- `app.py`：用 context processor 讓所有模板都能用 `_()` 和 `lang`；新增切換語言的路由（設定 cookie `lang`，有效一年，再導回原本的頁面）
  - **導回的網址只能是站內路徑**（以 `/` 開頭、不能是 `//`），避免被拿來把人導到別的網站
- `base.html`：`<html lang="...">` 跟著語言改；放入 `window.I18N`；載入 `static/i18n.js`
- 改了 `static/` 要把 `sw.js` 的 `VERSION` 加一

## 三、翻譯原則

- 英文盡量短：手機的底部導覽列和按鈕很窄，英文通常比中文長。每翻完一頁，用手機寬度（375px）檢查有沒有換行、被切掉。
- 同一個詞全站用一樣的翻譯，照下面的對照表；新詞加進表裡。
- Claude 先翻初稿，組員至少一人看過再合併。

| 中文 | 英文 |
|---|---|
| 首頁 | Home |
| 找店家 | Explore |
| 幫我決定 | Decide |
| 校園地圖／地圖 | Campus map／Map |
| 評分留言／評分 | Reviews |
| 聊天 | Chat |
| 找朋友／好友 | Friends |
| 個人資料 | Profile |
| 房間（畫面上叫「群組」） | Group |
| 主辦人 | Host |
| 附議／拒絕（投票） | Yes／No |
| 好友代碼 | Friend code |
| 好友邀請 | Friend requests（分頁名稱 Requests） |
| 顯示名稱／使用者名稱 | Display name／Username |
| 投票 | Poll |
| 通知 | Notifications |
| 營業中 | Open now |
| 幫我推薦 | Recommend for me |
| 加權轉盤 | Weighted wheel |
| 擲骰子 | Roll the dice |
| 人潮（空／普通／擠） | Crowd (Quiet / Moderate / Busy) |
| 登入／註冊／登出 | Log in／Sign up／Log out |
| 語言 | Language |
| 查看個人資料 | View profile |
| 回報問題 | Report a problem |
| 建議新增店家 | Suggest a place |
| 回報後台 | Reports admin |
| 返回 | Back |
| 開始抽 | Let's pick |

## 四、階段

| 階段 | 內容 | 時程 |
|---|---|---|
| 0 基礎 | 第二節的新檔案、路由、`base.html` 的 `_()` 和 `window.I18N`；側邊欄和個人資料頁的語言切換 | demo 前 |
| 1 外框＋首頁 | `base.html`（頁首、底部導覽列、側邊欄）、`home.html` | demo 前 |
| 2 店家相關（已完成） | 分四小步，每步各自 commit：<br>2a Python 顯示文字（`utils.py` 價格／營業時間／公休／區域／備註、`recommend.py`、`report_service.py` 人潮部分、`review_service.py`、`places_api.py`、`app.py` 店家頁面的訊息）<br>2b 找店家（`info.html`、`_shop_cards.html`、`_crowd.html`、`shop.html`、`_map.html`、`info.js`、`crowd.js`、`geo.js`；店家類別標籤）<br>2c 幫我決定（`dice.html`、`_dice_result.html`、`_mode_picker.html`、`_rec_*.html`、`recommend.js`、`wheel.js`）<br>2d 評分留言與地圖（`review.html`、`_review_card.html`、`map.html`、`message.html`、`map3d.js`、`map.js`） | demo 前 |
| 3 帳號與社交（已完成） | 分四小步，每步各自 commit：3a Python 訊息（`auth_service`、`room_service`、`chat_service`、`app.py` 相關路由；聊天訊息讀出來時才翻；通知讀取時依種類＋房間名稱、投票標題組句子，查不到時退回資料庫存的中文）、3b 帳號頁、3c 好友與聊天、3d 房間與投票。範圍：`login.html`、`register.html`、`profile.html`、`friends.html`、`_chat_dialog.html`、`rooms.html`、`room_detail.html`、`poll_create.html`、`_notifications.html` 和對應 JS；`chat_service.py` 的點選式訊息（存的是代號，顯示時翻譯，所以雙方會各自看到自己的語言）；帳號、好友、房間的 Python 錯誤訊息 | demo 前 |
| 4 其他（已完成） | 4a 回報表單的 Python 訊息（`report_service.py`：限頻、字數、選項；選項的值存中文、只翻顯示）；4b 三個回報頁、`_report_common.html`、`report.js`、`offline.html`。離線頁中英並列不用 `_()`（service worker 安裝時存進手機，之後不會跟著語言切換）。後台 `admin_reports.html` 只有組員用，決定不翻 | demo 前 |

## 五、demo 前的順序

1. 先把 `feature-ui-redesign` 合併進 `main`、部署、用手機測過。**介面改版比多國語言重要，demo 要以它為主。**
2. 從最新的 `main` 開 `feature-i18n`，做階段 0、1。
3. 測試沒問題才合併部署；來不及或不穩定，就 demo 不展示這個功能，不要硬上。

## 六、交代 Claude Code 的指令

**階段 0**
> 照 `docs/i18n-plan.md` 做階段 0。先列計畫給我看，確認後再寫。
> 完成標準：`python -m unittest discover -s tests` 全部通過；側邊欄和個人資料頁可以切換「繁體中文／English」，切換後重新整理還記得；沒有翻譯的文字照常顯示中文；`<html lang>` 會跟著變。

**階段 1**
> 照 `docs/i18n-plan.md` 做階段 1：`base.html`、`home.html` 的文字改用 `_()`，英文照第三節的對照表，寫進 `translations/en.json`。
> 完成標準：英文模式下頁首、底部導覽列、側邊欄、首頁全是英文；用 375px 寬檢查沒有文字被切掉或換行；`tools/i18n_check.py` 顯示這兩個檔案沒有漏網的中文；`sw.js` 的 `VERSION` 加一。
