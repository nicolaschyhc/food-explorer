// 每個密碼欄的「顯示／隱藏」說明文字（給螢幕閱讀器念）：[還沒顯示時, 已經顯示時]
// 整句一起翻譯：英文的字順和中文不同，不能把「顯示」和「密碼」拼起來
const ARIA_LABELS = {
  "password": [t("顯示密碼"), t("隱藏密碼")],
  "confirm-password": [t("顯示確認密碼"), t("隱藏確認密碼")],
  "current-password": [t("顯示目前密碼"), t("隱藏目前密碼")],
  "new-password": [t("顯示新密碼"), t("隱藏新密碼")],
  "confirm-new-password": [t("顯示確認新密碼"), t("隱藏確認新密碼")],
};

document.querySelectorAll("[data-password-toggle]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.passwordToggle);
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.textContent = show ? t("隱藏") : t("顯示");
    button.setAttribute("aria-pressed", String(show));
    const pair = ARIA_LABELS[input.id] || ARIA_LABELS.password;
    button.setAttribute("aria-label", show ? pair[1] : pair[0]);
  });
});

document.querySelectorAll("[data-auth-form]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('[type="submit"]');
    const status = form.querySelector("[data-auth-status]");
    const originalText = button.textContent;

    if (!navigator.onLine) {
      status.textContent = t("目前沒有網路連線，請連線後再試。");
      return;
    }

    button.disabled = true;
    button.textContent = t("處理中…");
    status.textContent = "";
    try {
      const response = await fetch(form.action, {
        method: "POST",
        body: new FormData(form),
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      let result;
      try {
        result = await response.json();
      } catch {
        status.textContent = t("伺服器暫時無法處理，請稍後再試。");
        return;
      }
      if (!response.ok || !result.success) {
        status.textContent = result.message || t("伺服器暫時無法處理，請稍後再試。");
        return;
      }
      window.location.assign(result.redirect);
    } catch (error) {
      status.textContent = t("連線失敗，請檢查網路後再試。");
    } finally {
      button.disabled = false;
      button.textContent = originalText;
    }
  });
});
