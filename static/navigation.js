(() => {
  const menu = document.getElementById("site-menu");
  const backdrop = document.getElementById("menu-backdrop");
  const toggle = document.querySelector(".menu-toggle");
  const closeButton = document.querySelector(".menu-close");

  if (menu && backdrop && toggle) {
    const closeMenu = () => {
      menu.classList.remove("open");
      menu.hidden = true;
      backdrop.hidden = true;
      document.body.classList.remove("menu-open");
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-label", t("開啟導覽選單"));   // t()：static/i18n.js 的翻譯函式
    };

    const openMenu = () => {
      menu.hidden = false;
      backdrop.hidden = false;
      requestAnimationFrame(() => menu.classList.add("open"));
      document.body.classList.add("menu-open");
      toggle.setAttribute("aria-expanded", "true");
      toggle.setAttribute("aria-label", t("關閉導覽選單"));
      menu.querySelector("a")?.focus();
    };

    toggle.addEventListener("click", () => {
      if (menu.hidden) openMenu();
      else closeMenu();
    });
    closeButton?.addEventListener("click", closeMenu);
    backdrop.addEventListener("click", closeMenu);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !menu.hidden) {
        closeMenu();
        toggle.focus();
      }
    });
    menu.addEventListener("click", (event) => {
      if (event.target.closest("a")) closeMenu();
    });
  }

  if (document.body.dataset.authenticated === "true") {
    const csrfToken = document.body.dataset.csrfToken;
    const updatePresence = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const response = await fetch("/api/presence", {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams({ csrf_token: csrfToken }),
          cache: "no-store",
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
      } catch (error) {
        console.error("無法更新好友在線狀態。", error);
      }
    };

    updatePresence();
    window.setInterval(updatePresence, 60 * 1000);
    document.addEventListener("visibilitychange", updatePresence);
  }
})();
