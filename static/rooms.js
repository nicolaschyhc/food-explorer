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

// 發起投票頁：搜尋店家時只換掉店家清單，不重新整理整頁
// （原本搜尋是送出 GET 表單 → 整頁重新載入 → 已填的標題、內文、勾選全部消失）。
// 做法：用 fetch 在背景抓「同一頁 ?q=關鍵字」的 HTML，用 DOMParser 把文字變成網頁結構，
// 只取出裡面的店家清單換上來。已勾選的店家留在清單最上面，所以就算不在搜尋結果裡，送出時也會帶上。
(() => {
  const searchForm = document.getElementById("poll-shop-search-form");
  const queryInput = document.getElementById("poll-shop-query");
  const list = document.querySelector(".poll-shop-options");
  const pollForm = document.querySelector(".poll-create-form");
  if (!searchForm || !queryInput || !list || !pollForm) return;

  let latestRequest = 0;   // 連續搜尋時，只採用最後一次的結果（避免慢的舊結果蓋掉新的）

  async function searchShops() {
    const requestId = ++latestRequest;
    const url = new URL(searchForm.action, window.location.origin);
    const keyword = queryInput.value.trim();
    if (keyword) url.searchParams.set("q", keyword);
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error(String(response.status));
      const html = await response.text();
      if (requestId !== latestRequest) return;
      const page = new DOMParser().parseFromString(html, "text/html");
      const newList = page.querySelector(".poll-shop-options");
      if (!newList) throw new Error("no list");

      // 先留下已勾選的店家（直接搬原本的元素，勾選狀態不會不見）
      const checked = [...list.querySelectorAll('input[name="store_id"]:checked')]
        .map((input) => input.closest(".poll-shop-option"));
      const checkedIds = new Set(checked.map((label) => label.querySelector("input").value));
      // 再加上搜尋結果裡還沒勾選的店（已勾選的不重複出現）
      const results = [...newList.children].filter((item) => {
        const input = item.querySelector('input[name="store_id"]');
        return !input || !checkedIds.has(input.value);
      });
      // 有勾選的店時，就不顯示「找不到符合的店家」那行，避免看起來像清單是空的
      const shown = checked.length ? results.filter((item) => item.querySelector("input")) : results;
      list.replaceChildren(...checked, ...shown);
    } catch {
      if (requestId === latestRequest) window.alert(t("網路連線失敗，請稍後再試。"));
    }
  }

  // 按「搜尋」或在搜尋框按 Enter 都會觸發這個表單的 submit；攔下來改成在背景搜尋
  searchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    searchShops();
  });

  // 搜尋框清空（按 × 或把字刪光）時，自動恢復顯示全部店家
  queryInput.addEventListener("input", () => {
    if (queryInput.value.trim() === "") searchShops();
  });

  // 送出前先檢查勾選數量（伺服器也會再檢查一次）
  pollForm.addEventListener("submit", (event) => {
    const count = pollForm.querySelectorAll('input[name="store_id"]:checked').length;
    if (count < 1 || count > 10) {
      event.preventDefault();
      window.alert(t("候選店家需為 1 到 10 間。"));
    }
  });
})();

// 鈴鐺和通知列表的程式搬到 static/notifications.js（好友私訊頁也要用）
