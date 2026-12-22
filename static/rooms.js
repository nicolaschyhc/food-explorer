document.querySelectorAll("[data-open-create]").forEach((button) => {
  button.addEventListener("click", () => {
    const dialog = document.querySelector("[data-create-dialog]");
    if (dialog && typeof dialog.showModal === "function") dialog.showModal();
  });
});

document.querySelectorAll("[data-close-create]").forEach((button) => {
  button.addEventListener("click", () => {
    button.closest("dialog")?.close();
  });
});

document.querySelectorAll("[data-open-invite]").forEach((button) => {
  button.addEventListener("click", () => {
    const dialog = document.querySelector("[data-invite-dialog]");
    if (dialog && typeof dialog.showModal === "function") dialog.showModal();
  });
});

document.querySelectorAll("[data-close-invite]").forEach((button) => {
  button.addEventListener("click", () => {
    button.closest("dialog")?.close();
  });
});

document.querySelectorAll("[data-confirm-close]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm("確定要終止投票嗎？")) event.preventDefault();
  });
});

document.querySelectorAll("[data-confirm-leave]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm("確定要離開這個房間嗎？")) event.preventDefault();
  });
});

document.querySelectorAll("[data-confirm-dissolve]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm("確定要解散這個房間嗎？")) event.preventDefault();
  });
});

const csrfToken = document.body?.dataset.csrfToken;
document.querySelectorAll("[data-vote-url]").forEach((button) => {
  button.addEventListener("click", async () => {
    const card = button.closest(".poll-option");
    card?.classList.add("poll-vote-loading");
    try {
      const body = new FormData();
      body.set("csrf_token", csrfToken || "");
      body.set("option_id", button.dataset.optionId);
      body.set("choice", button.dataset.choice);
      const response = await fetch(button.dataset.voteUrl, {
        method: "POST",
        body,
      });
      const result = await response.json();
      if (!response.ok || !result.success) {
        window.alert(result.message || "暫時無法寫入投票。");
        return;
      }
      window.location.reload();
    } catch {
      window.alert("網路連線失敗，請稍後再試。");
    } finally {
      card?.classList.remove("poll-vote-loading");
    }
  });
});

const bell = document.querySelector("[data-notification-bell]");
const panel = document.querySelector("[data-notification-panel]");
async function loadNotifications() {
  if (!bell || !panel) return;
  const list = panel.querySelector("[data-notification-list]");
  try {
    const response = await fetch("/api/notifications");
    const result = await response.json();
    if (!response.ok || !result.success) throw new Error(result.message);
    const badge = document.querySelector("[data-notification-count]");
    if (badge) {
      badge.textContent = String(result.unread);
      badge.hidden = result.unread === 0;
    }
    // 好友對話的未讀訊息（每位好友一項），點了直接打開那位好友的對話框
    const chats = result.chats || [];
    if (!result.notifications.length && !chats.length) {
      list.innerHTML = '<p class="room-empty">目前沒有通知。</p>';
      return;
    }
    // ⚠️ 房間名稱、投票標題、好友名字都是使用者自己輸入的，
    //    一律用 textContent 放進頁面（不用 innerHTML），避免被塞進會執行的程式碼
    const makeItem = (href, text) => {
      const link = document.createElement("a");
      link.className = "notification-item";
      link.href = href;
      link.textContent = text;
      return link;
    };
    list.replaceChildren(
      ...chats.map((chat) => makeItem(
        `/friends?tab=list&chat=${encodeURIComponent(chat.friend_code)}`,
        `💬 ${chat.display_name} 傳來 ${chat.count} 則訊息`,
      )),
      ...result.notifications.map((item) => makeItem(
        `/rooms/${encodeURIComponent(item.room_id)}`,
        item.message,
      )),
    );
  } catch (error) {
    list.innerHTML = '<p class="room-empty">暫時無法讀取通知。</p>';
  }
}

bell?.addEventListener("click", async () => {
  panel.hidden = false;
  await loadNotifications();
  const body = new FormData();
  body.set("csrf_token", csrfToken || "");
  await fetch("/api/notifications/read", { method: "POST", body });
  const badge = document.querySelector("[data-notification-count]");
  if (badge) badge.hidden = true;
});

document.querySelector("[data-close-notifications]")?.addEventListener("click", () => {
  panel.hidden = true;
});

loadNotifications();
