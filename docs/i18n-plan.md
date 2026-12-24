# NTHU EAT 多國語言（繁中／英文）計畫

最後更新：2026-12-23
給 Claude Code 和組員看的計畫。大功能，照 `CLAUDE.md` 的規則：每個階段先列計畫、確認後再寫。

## 一、已決定的事

| 項目 | 決定 |
|---|---|
| 語言 | 繁體中文（預設）＋英文；之後要加語言，只要多一個翻譯檔 |
| 預設語言 | 一律繁中，不看瀏覽器語言；使用者自己切換後記住選擇 |
| 切換位置 | 側邊欄的「語言 Language」、個人資料頁的「語言 Language」列（設計圖 06、14 已有） |
| 不翻譯 | 店家名稱、地址、備註（試算表資料）；使用者寫的內容（評論、顯示名稱、房間名稱、投票標題與選項） |
| 要翻譯 | 介面文字、按鈕、錯誤訊息、JS 產生的文字、好友對話的點選式訊息、店家類別標籤（十幾個，跟介面一起翻） |
| 時程 | demo 前只做階段 0＋1（外框、首頁、切換按鈕）；其他階段 demo 後再做 |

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
- **JS**：`base.html` 把翻譯字典放到 `window.I18N`，JS 裡用 `t('找店家')`；中文模式時字典是空的，直接顯示原文。
- **Python 錯誤訊息**：服務層（`auth_service.py`、`room_service.py` 等）照舊寫中文，在顯示的地方（`app.py` 或模板）才翻譯。有變數的訊息要改成佔位符寫法，不然對不到翻譯。

### 要新增的檔案

| 檔案 | 內容 |
|---|---|
| `i18n.py` | 讀 `translations/*.json`（啟動時讀一次）、`get_lang()`（從 cookie 讀，只接受 `zh-Hant`、`en`，其他一律繁中）、`t(text, **kwargs)`（翻譯＋填入佔位符，找不到就回原文） |
| `translations/en.json` | 英文翻譯 |
| `static/i18n.js` | `window.t()`，要比其他 JS 先載入 |
| `tools/i18n_check.py` | 列出模板和 JS 裡還沒包起來、或包了但 `en.json` 沒翻譯的中文，方便追進度 |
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
| 房間 | Room |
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
| 2 店家相關 | `info.html`、`_shop_cards.html`、`_crowd.html`、`dice.html`、`_rec_*.html`、`review.html`、`shop.html`、`map.html`，以及 `info.js`、`recommend.js`、`wheel.js`、`crowd.js`、`map3d.js`、`map.js`、`geo.js` 的文字；店家類別標籤 | demo 後 |
| 3 帳號與社交 | `login.html`、`register.html`、`profile.html`、`friends.html`、`_chat_dialog.html`、`rooms.html`、`room_detail.html`、`poll_create.html`、`_notifications.html` 和對應 JS；`chat_service.py` 的點選式訊息（存的是代號，顯示時翻譯，所以雙方會各自看到自己的語言）；Python 錯誤訊息 | demo 後 |
| 4 其他 | 回報頁、`offline.html`、營業時間的星期（`utils.format_hours`）；後台 `admin_reports.html` 只有組員用，可以不翻 | 有空再做 |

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
