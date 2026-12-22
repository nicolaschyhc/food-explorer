document.querySelectorAll("[data-password-toggle]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.passwordToggle);
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.textContent = show ? "隱藏" : "顯示";
    button.setAttribute("aria-pressed", String(show));
    const label = button.dataset.label || (
      input.id === "password" ? "密碼"
      : input.id === "confirm-password" ? "確認密碼"
      : input.id === "current-password" ? "目前密碼"
      : input.id === "new-password" ? "新密碼"
      : input.id === "confirm-new-password" ? "確認新密碼"
      : "密碼"
    );
    button.setAttribute("aria-label", `${show ? "隱藏" : "顯示"}${label}`);
  });
});

document.querySelectorAll("[data-auth-form]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('[type="submit"]');
    const status = form.querySelector("[data-auth-status]");
    const originalText = button.textContent;

    if (!navigator.onLine) {
      status.textContent = "目前沒有網路連線，請連線後再試。";
      return;
    }

    button.disabled = true;
    button.textContent = "處理中…";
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
        status.textContent = "伺服器暫時無法處理，請稍後再試。";
        return;
      }
      if (!response.ok || !result.success) {
        status.textContent = result.message || "伺服器暫時無法處理，請稍後再試。";
        return;
      }
      window.location.assign(result.redirect);
    } catch (error) {
      status.textContent = "連線失敗，請檢查網路後再試。";
    } finally {
      button.disabled = false;
      button.textContent = originalText;
    }
  });
});
