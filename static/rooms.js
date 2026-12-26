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

// 房間頁：投票進行中的「＋ 新增選項」。
// 展開時才載入店家清單（跟發起投票頁一樣，從「發起投票頁 ?q=關鍵字」的 HTML 取出店家清單），
// 已經在這個投票裡的店不顯示；勾選數量不能超過剩下的名額（伺服器也會再檢查一次）。
document.querySelectorAll("[data-add-options]").forEach((details) => {
  const list = details.querySelector("[data-add-list]");
  const queryInput = details.querySelector("[data-add-query]");
  const form = details.querySelector("form");
  const remaining = Number(details.dataset.remaining) || 0;
  const existing = new Set((details.dataset.existing || "").split(",").filter(Boolean));
  let latestRequest = 0;   // 連續搜尋時只採用最後一次的結果
  let loaded = false;

  function checkedBoxes() {
    return [...list.querySelectorAll('input[name="store_id"]:checked')];
  }

  async function loadShops() {
    const requestId = ++latestRequest;
    const url = new URL(details.dataset.searchUrl, window.location.origin);
    const keyword = queryInput.value.trim();
    if (keyword) url.searchParams.set("q", keyword);
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error(String(response.status));
      const html = await response.text();
      if (requestId !== latestRequest) return;
      const page = new DOMParser().parseFromString(html, "text/html");
      // 已勾選的留在最上面（搬原本的元素，勾選狀態不會不見）
      const checked = checkedBoxes().map((input) => input.closest(".poll-shop-option"));
      const checkedIds = new Set(checked.map((label) => label.querySelector("input").value));
      // 搜尋結果：去掉已經在投票裡的、已經勾選的
      const results = [...page.querySelectorAll(".poll-shop-options .poll-shop-option")].filter((label) => {
        const id = label.querySelector('input[name="store_id"]')?.value;
        return id && !existing.has(id) && !checkedIds.has(id);
      });
      if (!checked.length && !results.length) {
        const empty = document.createElement("p");
        empty.className = "friend-empty";
        empty.textContent = t("找不到符合的店家。");
        list.replaceChildren(empty);
        return;
      }
      list.replaceChildren(...checked, ...results);
    } catch {
      if (requestId === latestRequest) window.alert(t("網路連線失敗，請稍後再試。"));
    }
  }

  // 第一次展開才載入，沒展開的投票不會多抓資料
  details.addEventListener("toggle", () => {
    if (details.open && !loaded) {
      loaded = true;
      loadShops();
    }
  });
  details.querySelector("[data-add-search]").addEventListener("click", loadShops);
  queryInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();   // 不要送出新增選項的表單，改成搜尋
      loadShops();
    }
  });
  // 搜尋框清空時恢復顯示全部店家
  queryInput.addEventListener("input", () => {
    if (queryInput.value.trim() === "") loadShops();
  });
  // 勾超過剩下的名額就取消這一格
  list.addEventListener("change", (event) => {
    if (event.target.matches('input[name="store_id"]') && checkedBoxes().length > remaining) {
      event.target.checked = false;
      window.alert(t("還能再加 {n} 間。", { n: remaining }));
    }
  });
  form.addEventListener("submit", (event) => {
    if (!checkedBoxes().length) {
      event.preventDefault();
      window.alert(t("請選擇要新增的店家。"));
    }
  });
});

// 鈴鐺和通知列表的程式搬到 static/notifications.js（好友私訊頁也要用）
