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
    if (!window.confirm(t("確定要終止投票嗎？"))) event.preventDefault();
  });
});

document.querySelectorAll("[data-confirm-leave]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(t("確定要離開這個房間嗎？"))) event.preventDefault();
  });
});

document.querySelectorAll("[data-confirm-dissolve]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(t("確定要解散這個房間嗎？"))) event.preventDefault();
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
        window.alert(result.message || t("暫時無法寫入投票。"));
        return;
      }
      window.location.reload();
    } catch {
      window.alert(t("網路連線失敗，請稍後再試。"));
    } finally {
      card?.classList.remove("poll-vote-loading");
    }
  });
});

// 鈴鐺和通知列表的程式搬到 static/notifications.js（好友私訊頁也要用）
