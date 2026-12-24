/*
  好友對話框（好友列表頁 /friends?tab=list）
  - 點好友旁邊的 💬 → 打開對話框，向 /api/chat/<好友代碼> 拿最近的訊息
  - 對話框開著時，每 5 秒問一次有沒有新訊息（只拿比「最後一則」更新的）
  - 使用者不能打字，只能點「上拉選單」裡的選項送出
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

  let friendCode = null;   // 目前在跟誰對話
  let lastId = 0;          // 畫面上最後一則訊息的 id，問新訊息時用
  let pollTimer = null;
  let loading = false;     // 正在等伺服器回應時，不重複發請求
  let sending = false;
  let shops = null;        // 推薦用的店家清單，第一次打開才下載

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
  }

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
    const sheetButton = event.target.closest("[data-open-sheet]");
    if (sheetButton) {
      toggleSheet(sheetButton.dataset.openSheet);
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
