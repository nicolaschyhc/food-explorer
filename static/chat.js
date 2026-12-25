/*
  好友對話框（好友列表頁 /friends?tab=list）
  - 點好友旁邊的 💬 → 打開對話框，向 /api/chat/<好友代碼> 拿最近的訊息
  - 對話框開著時，每 5 秒問一次有沒有新訊息（只拿比「最後一則」更新的）
  - 使用者不能打字，只能點「上拉選單」裡的選項送出
  - 「??:?? 可以嗎？」用時間軸（滑桿＋ − ＋ 按鈕）選時間，送出的代號是 time_1215 這種格式
  - 訊息選單最上方可以切換「精簡／完整」，選擇會記在這支手機（localStorage）
  - 帶連結的訊息（用轉盤決定吧！）會多一顆連結；會讓對方回答的問題（要揪其他人嗎？）會多回答按鈕
  - 對方回答「要！」之後，泡泡裡有「從好友選人」，選一位好友就送出邀請給他
  - 網址帶 ?chat=好友代碼 時（從 🔔 通知點進來），會自動打開那位好友的對話框

  ⚠️ 安全：訊息、店名、好友名字一律用 textContent 放進頁面，不用 innerHTML，
     這樣就算內容裡有 <script> 之類的字，也只會被當成文字顯示，不會被執行。
*/
(() => {
  const dialog = document.querySelector("[data-chat-dialog]");
  if (!dialog) return;

  const POLL_MS = 5000;   // 每幾毫秒問一次新訊息（5000 毫秒 = 5 秒）
  const MAX_SHOP_RESULTS = 30;   // 推薦店家清單最多顯示幾間

  const csrfToken = document.body.dataset.csrfToken || "";
  const nameEl = dialog.querySelector("[data-chat-name]");
  const log = dialog.querySelector("[data-chat-log]");
  const emptyHint = dialog.querySelector("[data-chat-empty]");
  const errorEl = dialog.querySelector("[data-chat-error]");
  const sheets = dialog.querySelectorAll("[data-chat-sheet]");
  const shopSheet = dialog.querySelector("#chat-sheet-shop");
  const shopSearch = dialog.querySelector("[data-chat-shop-search]");
  const shopList = dialog.querySelector("[data-chat-shop-list]");
  const timeSheet = dialog.querySelector("#chat-sheet-time");
  const timeRange = dialog.querySelector("[data-chat-time-range]");
  const timePreview = dialog.querySelector("[data-chat-time-preview]");
  // 時間軸的數字都是「從 0 點起算的分鐘」，例如 720 = 12:00（來自 chat_service.py）
  const TIME_START = Number(timeSheet.dataset.timeStart);
  const TIME_END = Number(timeSheet.dataset.timeEnd);
  const TIME_STEP = Number(timeSheet.dataset.timeStep);
  const messageSheet = dialog.querySelector("#chat-sheet-messages");
  const friendSheet = dialog.querySelector("#chat-sheet-friends");
  const friendSearch = dialog.querySelector("[data-chat-friend-search]");
  const friendList = dialog.querySelector("[data-chat-friend-list]");
  const friendStatus = dialog.querySelector("[data-chat-friend-status]");
  const PICK_FRIEND_KEY = dialog.dataset.pickFriendKey;   // 收到這個回答（「要！」）才能選好友揪人
  const MODE_STORAGE_KEY = "chatMenuMode";                 // localStorage 裡記住「精簡／完整」的名字

  let friendCode = null;   // 目前在跟誰對話
  let lastId = 0;          // 畫面上最後一則訊息的 id，問新訊息時用
  let pollTimer = null;
  let loading = false;     // 正在等伺服器回應時，不重複發請求
  let sending = false;
  let shops = null;        // 推薦用的店家清單，第一次打開才下載
  let answerOf = {};       // 回答的代號 → 它回答的是哪個問題（例如 ask_more_yes → ask_more），收起回答按鈕用
  let timePicked = false;  // 使用者動過時間軸了嗎？沒動過的話，每次打開都重新預設成「現在之後」

  // ---------- 小工具 ----------
  function showError(text) {
    errorEl.textContent = text || "";
    errorEl.hidden = !text;
  }

  // 伺服器給的是 UTC 時間（結尾 Z），new Date 會自動換成手機的當地時間
  function timeText(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const sameDay = date.toDateString() === new Date().toDateString();
    const time = date.toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", hour12: false });
    return sameDay ? time : `${date.getMonth() + 1}/${date.getDate()} ${time}`;
  }

  function apiUrl(code) {
    // encodeURIComponent：把代碼轉成可以安全放進網址的格式
    return `/api/chat/${encodeURIComponent(code)}`;
  }

  // ---------- 畫出一則訊息 ----------
  function addMessage(message) {
    if (message.id <= lastId) return;   // 已經畫過（例如送出後，輪詢又拿到同一則）
    lastId = message.id;
    emptyHint.hidden = true;

    const bubble = document.createElement("div");
    bubble.className = `chat-bubble ${message.mine ? "mine" : "theirs"} kind-${message.kind}`;

    const text = document.createElement("span");
    text.className = "chat-text";
    text.textContent = message.text;
    bubble.appendChild(text);

    if (message.kind === "link") {
      // 帶連結的訊息（例如「用轉盤決定吧！」→ 打開轉盤）
      const link = document.createElement("a");
      link.className = "chat-shop-link";
      link.href = message.link_url;
      link.textContent = `${message.link_text} ›`;
      bubble.appendChild(link);
    }

    if (message.kind === "ask") {
      bubble.dataset.ask = message.key;
      message.answers.forEach((answer) => { answerOf[answer.key] = message.key; });
      if (!message.mine) {
        // 對方問我的問題：下面放回答按鈕，點了就送出那個回答（用下面的事件委派處理 data-message-key）
        const answers = document.createElement("div");
        answers.className = "chat-answers";
        message.answers.forEach((answer) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "chat-answer";
          button.dataset.messageKey = answer.key;
          button.textContent = answer.text;
          answers.appendChild(button);
        });
        bubble.appendChild(answers);
      }
    }

    // 我回答過了 → 把那個問題的回答按鈕收起來（重新打開對話框時也一樣，因為訊息是照順序畫的）
    if (message.mine && answerOf[message.key]) {
      log.querySelectorAll(`.chat-bubble.theirs[data-ask="${answerOf[message.key]}"] .chat-answers`)
        .forEach((el) => el.remove());
    }

    // 對方回答「要！」（要揪其他人）→ 我這邊多一顆「從好友選人」
    if (!message.mine && message.key === PICK_FRIEND_KEY) {
      const pick = document.createElement("button");
      pick.type = "button";
      pick.className = "chat-shop-link chat-pick-friend";
      pick.dataset.openSheet = "chat-sheet-friends";
      pick.textContent = `${t("從好友選人")} ›`;
      bubble.appendChild(pick);
    }

    if (message.kind === "shop") {
      // 推薦店家：店名做成連結，點了打開店家頁
      const link = document.createElement("a");
      link.className = "chat-shop-link";
      link.href = `/shop/${encodeURIComponent(message.shop_id)}`;
      link.textContent = `${message.shop_name} ›`;
      bubble.appendChild(link);
    }

    const time = document.createElement("time");
    time.className = "chat-time";
    time.dateTime = message.created_at;
    time.textContent = timeText(message.created_at);
    bubble.appendChild(time);

    log.appendChild(bubble);
  }

  function scrollToBottom() {
    log.scrollTop = log.scrollHeight;
  }

  // ---------- 讀訊息 ----------
  async function loadMessages() {
    if (!friendCode || loading || document.visibilityState !== "visible") return;
    loading = true;
    const code = friendCode;
    try {
      const response = await fetch(`${apiUrl(code)}?after=${lastId}`, { cache: "no-store" });
      const result = await response.json();
      if (code !== friendCode) return;   // 等待期間使用者已經換了好友，丟掉這次結果
      if (!response.ok || !result.success) throw new Error(result.message);
      // 第一次載入，或使用者本來就在最底下 → 捲到最新；正在往上看舊訊息時不打擾
      const firstLoad = lastId === 0;
      const nearBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
      result.messages.forEach(addMessage);
      if (result.messages.length && (firstLoad || nearBottom)) scrollToBottom();
      showError("");
    } catch (error) {
      showError(error.message || t("網路連線失敗，稍後會再試。"));
    } finally {
      loading = false;
    }
  }

  // ---------- 送訊息 ----------
  async function send(messageKey, shopId) {
    if (!friendCode || sending) return;
    sending = true;
    dialog.classList.add("chat-sending");
    try {
      const body = new FormData();
      body.set("csrf_token", csrfToken);
      body.set("message_key", messageKey);
      if (shopId !== undefined) body.set("shop_id", shopId);
      const response = await fetch(apiUrl(friendCode), { method: "POST", body });
      const result = await response.json();
      if (!response.ok || !result.success) throw new Error(result.message);
      addMessage(result.sent);   // sent：伺服器回傳剛送出的那則訊息
      scrollToBottom();
      closeSheets();
      showError("");
    } catch (error) {
      showError(error.message || t("網路連線失敗，請稍後再試。"));
    } finally {
      sending = false;
      dialog.classList.remove("chat-sending");
    }
  }

  // ---------- 上拉選單（一次只開一個） ----------
  function closeSheets() {
    sheets.forEach((sheet) => sheet.classList.remove("open"));
    dialog.querySelectorAll(".chat-bar-btn").forEach((btn) => btn.setAttribute("aria-expanded", "false"));
  }

  function toggleSheet(id) {
    const sheet = dialog.querySelector(`#${id}`);
    const willOpen = !sheet.classList.contains("open");
    closeSheets();
    if (!willOpen) return;
    sheet.classList.add("open");
    const barButton = dialog.querySelector(`.chat-bar-btn[aria-controls="${id}"]`);
    if (barButton) barButton.setAttribute("aria-expanded", "true");
    if (sheet === shopSheet) openShopPicker();
    if (sheet === timeSheet) openTimePicker();
    if (sheet === friendSheet) openFriendPicker();
  }

  // ---------- 精簡／完整 ----------
  function setMode(mode) {
    messageSheet.dataset.mode = mode;
    messageSheet.querySelectorAll("[data-chat-mode]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.chatMode === mode));
    });
    // try：有些瀏覽器（例如無痕模式）不能用 localStorage，存不了也沒關係
    try { localStorage.setItem(MODE_STORAGE_KEY, mode); } catch (error) { /* 忽略 */ }
  }

  let savedMode = "compact";
  try { savedMode = localStorage.getItem(MODE_STORAGE_KEY) || "compact"; } catch (error) { /* 忽略 */ }
  setMode(savedMode === "full" ? "full" : "compact");

  // ---------- 揪人：從我的好友選一位，送出邀請 ----------
  // 好友名單直接用這一頁上的好友（每位好友旁邊的 💬 按鈕有 data-friend-code、data-friend-name），不用再問伺服器
  function otherFriends() {
    return Array.from(openButtons)
      .map((button) => ({ code: button.dataset.friendCode, name: button.dataset.friendName }))
      .filter((friend) => friend.code !== friendCode);
  }

  function openFriendPicker() {
    friendStatus.hidden = true;
    friendSearch.value = "";
    renderFriends();
    friendSearch.focus();
  }

  function renderFriends() {
    const keyword = friendSearch.value.trim().toLowerCase();
    const matched = otherFriends().filter((friend) => friend.name.toLowerCase().includes(keyword));
    if (!matched.length) {
      friendList.replaceChildren(hint(otherFriends().length ? t("找不到符合的好友。") : t("沒有其他好友可以揪。")));
      return;
    }
    friendList.replaceChildren(...matched.map((friend) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "chat-shop-option";
      button.textContent = friend.name;
      button.addEventListener("click", () => sendInvite(friend, button));
      return button;
    }));
  }

  friendSearch.addEventListener("input", renderFriends);

  // 邀請是傳給「另一位」好友，所以不放進現在這個對話框的訊息列表，只在選單裡顯示結果
  async function sendInvite(friend, button) {
    if (sending) return;
    sending = true;
    dialog.classList.add("chat-sending");
    try {
      const body = new FormData();
      body.set("csrf_token", csrfToken);
      body.set("message_key", friendSheet.dataset.inviteKey);
      const response = await fetch(apiUrl(friend.code), { method: "POST", body });
      const result = await response.json();
      if (!response.ok || !result.success) throw new Error(result.message);
      button.disabled = true;
      friendStatus.textContent = t("已邀請 {name}！", { name: friend.name });
      friendStatus.hidden = false;
      showError("");
    } catch (error) {
      showError(error.message || t("網路連線失敗，請稍後再試。"));
    } finally {
      sending = false;
      dialog.classList.remove("chat-sending");
    }
  }

  // ---------- 選時間：「??:?? 可以嗎？」 ----------
  // 分鐘數 → "12:15"（padStart：不滿兩位數前面補 0）
  function clockText(minutes) {
    return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
  }

  // 把分鐘數限制在時間軸範圍內，並對齊到一格（例如 5 分鐘一格）
  function snapTime(minutes) {
    const snapped = Math.round(minutes / TIME_STEP) * TIME_STEP;
    return Math.min(TIME_END, Math.max(TIME_START, snapped));
  }

  function showTime() {
    const clock = clockText(Number(timeRange.value));
    timePreview.textContent = t("{time} 可以嗎？", { time: clock });
    // 螢幕閱讀器念「12:15」，而不是念滑桿的數字 735
    timeRange.setAttribute("aria-valuetext", clock);
  }

  function openTimePicker() {
    if (!timePicked) {
      // 預設：現在往後最近的整 15 分（例如 11:52 → 12:00）；已經超過時間軸的範圍就用 12:00
      const now = new Date();
      const next = Math.ceil((now.getHours() * 60 + now.getMinutes() + 1) / 15) * 15;
      timeRange.value = next > TIME_END ? 12 * 60 : snapTime(next);
    }
    showTime();
    timeRange.focus();
  }

  timeRange.addEventListener("input", () => {
    timePicked = true;
    showTime();
  });

  // ---------- 推薦一間店 ----------
  async function openShopPicker() {
    if (shops === null) {
      try {
        const response = await fetch("/api/chat/shops", { cache: "no-store" });
        const result = await response.json();
        if (!response.ok || !result.success) throw new Error(result.message);
        shops = result.shops;
      } catch (error) {
        shopList.replaceChildren(hint(error.message || t("暫時讀不到店家資料。")));
        return;
      }
    }
    renderShops();
    shopSearch.focus();
  }

  function hint(text) {
    const p = document.createElement("p");
    p.className = "chat-hint";
    p.textContent = text;
    return p;
  }

  function renderShops() {
    const keyword = shopSearch.value.trim().toLowerCase();
    const matched = shops
      .filter((shop) => shop.name.toLowerCase().includes(keyword))
      .slice(0, MAX_SHOP_RESULTS);
    if (!matched.length) {
      shopList.replaceChildren(hint(t("找不到符合的店家。")));
      return;
    }
    shopList.replaceChildren(...matched.map((shop) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "chat-shop-option";
      button.textContent = shop.name;
      button.addEventListener("click", () => send(shopSheet.dataset.shopKey, shop.id));
      return button;
    }));
  }

  shopSearch.addEventListener("input", () => {
    if (shops) renderShops();
  });

  // ---------- 打開、關閉對話框 ----------
  function openChat(button) {
    friendCode = button.dataset.friendCode;
    lastId = 0;
    answerOf = {};
    nameEl.textContent = button.dataset.friendName;
    // 螢幕閱讀器念整句「和 ○○ 的對話」（畫面上只顯示名字）
    nameEl.parentElement.setAttribute("aria-label", t("和 {name} 的對話", { name: button.dataset.friendName }));
    log.querySelectorAll(".chat-bubble").forEach((el) => el.remove());
    emptyHint.hidden = false;
    showError("");
    closeSheets();
    dialog.showModal();

    // 打開就算讀過了：拿掉這位好友的未讀數字
    button.querySelector("[data-chat-unread]")?.remove();

    loadMessages();
    clearInterval(pollTimer);
    pollTimer = setInterval(loadMessages, POLL_MS);
  }

  // 對話框關閉（按 ×、按 Esc 都會觸發 close 事件）→ 停止輪詢
  dialog.addEventListener("close", () => {
    clearInterval(pollTimer);
    pollTimer = null;
    friendCode = null;
  });

  dialog.querySelector("[data-chat-close]").addEventListener("click", () => dialog.close());

  // 用「事件委派」：在對話框上聽一次點擊，再看點到的是哪種按鈕，就不用每顆按鈕各綁一次
  dialog.addEventListener("click", (event) => {
    const modeButton = event.target.closest("[data-chat-mode]");
    if (modeButton) {
      setMode(modeButton.dataset.chatMode);
      return;
    }
    const sheetButton = event.target.closest("[data-open-sheet]");
    if (sheetButton) {
      toggleSheet(sheetButton.dataset.openSheet);
      return;
    }
    // 時間軸的 − ＋：早／晚一格
    const nudge = event.target.closest("[data-time-nudge]");
    if (nudge) {
      timePicked = true;
      timeRange.value = snapTime(Number(timeRange.value) + Number(nudge.dataset.timeNudge));
      showTime();
      return;
    }
    // 送出時間：組成代號 time_1215（伺服器會再檢查一次是不是合法的時間）
    if (event.target.closest("[data-chat-time-send]")) {
      send(timeSheet.dataset.timePrefix + clockText(Number(timeRange.value)).replace(":", ""));
      return;
    }
    const option = event.target.closest("[data-message-key]");
    if (option) send(option.dataset.messageKey);
  });

  const openButtons = document.querySelectorAll("[data-chat-open]");
  openButtons.forEach((button) => {
    button.addEventListener("click", () => openChat(button));
  });

  // 從 🔔 通知點進來：網址是 /friends?tab=list&chat=好友代碼
  const wanted = new URLSearchParams(window.location.search).get("chat");
  if (wanted) {
    const target = Array.from(openButtons).find(
      (button) => button.dataset.friendCode.toUpperCase() === wanted.toUpperCase()
    );
    if (target) openChat(target);
  }
})();
