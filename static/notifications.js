// 通知（介面改版 12）：鈴鐺按鈕和通知列表。
// 畫面在 templates/_notifications.html，「好友私訊」和「群組聊天」兩頁都會載入這個檔案。
// 原本這段程式寫在 static/rooms.js，因為好友私訊頁也要有鈴鐺，所以搬到這裡共用。
(() => {
  const bell = document.querySelector("[data-notification-bell]");
  const panel = document.querySelector("[data-notification-panel]");
  if (!bell || !panel) return;

  const list = panel.querySelector("[data-notification-list]");
  const badge = document.querySelector("[data-notification-count]");
  const iconTemplate = panel.querySelector("[data-notification-icons]");
  const csrfToken = document.body?.dataset.csrfToken;

  // 每種通知的圖示和第二行說明（第一行是通知內容本身）
  const KINDS = {
    room_invite: { icon: "invite", hint: t("到群組聊天接受或婉拒") },
    poll_started: { icon: "vote", hint: t("點一下去投票") },
    poll_closed: { icon: "vote", hint: t("點一下看投票結果") },
    chat: { icon: "chat", hint: t("點一下打開對話") },
  };

  // 時間顯示成台北時間：今天的只顯示「時:分」，更早的顯示「月/日」。
  // 資料庫存的是 UTC（結尾有 Z），Intl.DateTimeFormat 可以指定時區換算。
  const TAIPEI = "Asia/Taipei";
  const dayFormat = new Intl.DateTimeFormat("zh-TW", { timeZone: TAIPEI, year: "numeric", month: "2-digit", day: "2-digit" });
  const timeFormat = new Intl.DateTimeFormat("zh-TW", { timeZone: TAIPEI, hour: "2-digit", minute: "2-digit", hour12: false });
  const dateFormat = new Intl.DateTimeFormat("zh-TW", { timeZone: TAIPEI, month: "numeric", day: "numeric" });
  function formatTime(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const isToday = dayFormat.format(date) === dayFormat.format(new Date());
    return isToday ? timeFormat.format(date) : dateFormat.format(date);
  }

  // 從 <template> 複製一個圖示（找不到就用鈴鐺）
  function cloneIcon(name) {
    const holder = iconTemplate?.content.querySelector(`[data-icon="${name}"]`)
      || iconTemplate?.content.querySelector('[data-icon="bell"]');
    return holder ? holder.firstElementChild.cloneNode(true) : document.createTextNode("");
  }

  // 做一張通知卡片。
  // ⚠️ 房間名稱、投票標題、好友名字都是使用者自己輸入的，
  //    一律用 textContent 放進頁面（不用 innerHTML），避免被塞進會執行的程式碼
  function makeItem({ href, kind, title, time, unread }) {
    const info = KINDS[kind] || { icon: "bell", hint: "" };
    const link = document.createElement("a");
    link.className = "notification-item" + (unread ? " unread" : "");
    link.href = href;

    const mark = document.createElement("span");
    mark.className = "notification-icon";
    mark.append(cloneIcon(info.icon));

    const text = document.createElement("span");
    text.className = "notification-text";
    const strong = document.createElement("strong");
    strong.textContent = title;
    const hint = document.createElement("span");
    hint.textContent = info.hint;
    text.append(strong, hint);

    const when = document.createElement("time");
    when.className = "notification-time";
    when.dateTime = time || "";
    when.textContent = time ? formatTime(time) : "";

    link.append(mark, text, when);
    return link;
  }

  function showMessage(message) {
    const p = document.createElement("p");
    p.className = "room-empty";
    p.textContent = message;
    list.replaceChildren(p);
  }

  async function loadNotifications() {
    try {
      const response = await fetch("/api/notifications");
      const result = await response.json();
      if (!response.ok || !result.success) throw new Error(result.message);
      if (badge) {
        badge.textContent = String(result.unread);
        badge.hidden = result.unread === 0;
      }
      // 兩種資料合在一起：好友對話的未讀訊息（每位好友一項）＋房間的通知，最新的排前面
      const chats = (result.chats || []).map((chat) => ({
        href: `/friends?tab=list&chat=${encodeURIComponent(chat.friend_code)}`,
        kind: "chat",
        title: t("{name} 傳來 {n} 則訊息", { name: chat.display_name, n: chat.count }),
        time: chat.latest_at,
        unread: true,
      }));
      const rooms = (result.notifications || []).map((item) => ({
        // 投票的通知加上 #poll-代號，點了直接捲到那個投票（一個群組可以同時有好幾個投票）
        href: `/rooms/${encodeURIComponent(item.room_id)}`
          + (item.poll_id ? `#poll-${encodeURIComponent(item.poll_id)}` : ""),
        kind: item.type,
        title: item.message,
        time: item.created_at,
        unread: !item.read_at,
      }));
      const items = [...chats, ...rooms].sort((a, b) => String(b.time).localeCompare(String(a.time)));
      if (!items.length) {
        showMessage(t("目前沒有通知。"));
        return;
      }
      list.replaceChildren(...items.map(makeItem));
    } catch (error) {
      showMessage(t("暫時無法讀取通知。"));
    }
  }

  function closePanel() {
    panel.hidden = true;
    document.body.classList.remove("notification-open");
    bell.focus();  // 關掉後把焦點還給鈴鐺，用鍵盤的人才不會迷路
  }

  bell.addEventListener("click", async () => {
    panel.hidden = false;
    document.body.classList.add("notification-open");  // 打開時讓後面的頁面不能捲動
    panel.querySelector("#notification-title")?.focus();
    await loadNotifications();
    // 看過就把房間通知標成已讀（好友訊息要打開那位好友的對話框才算讀過）
    const body = new FormData();
    body.set("csrf_token", csrfToken || "");
    await fetch("/api/notifications/read", { method: "POST", body });
    if (badge) badge.hidden = true;
  });

  panel.querySelector("[data-close-notifications]")?.addEventListener("click", closePanel);
  // 按 Esc 也能關
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) closePanel();
  });

  // 一進頁面先抓一次，讓鈴鐺上的未讀數字出現
  loadNotifications();
})();
