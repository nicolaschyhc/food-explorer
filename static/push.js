// 推播通知的開關：在個人資料頁（templates/profile.html）。開啟後會收到好友訊息、群組邀請、投票開始和結束的通知。
// 伺服器端的邏輯在 push_service.py，手機收到推播後由 static/sw.js 顯示通知。
//
// 新觀念：
// - Notification.permission：通知權限，"default"（還沒問過）、"granted"（允許）、"denied"（封鎖）
// - pushManager.subscribe()：向瀏覽器要一組「訂閱資料」，伺服器之後照它送推播
// - applicationServerKey：我們的 VAPID 公鑰，讓推播服務知道只有我們的伺服器能送
(() => {
  const row = document.querySelector("[data-push-setting]");
  if (!row) return;   // 伺服器沒設定金鑰，或不是個人資料頁

  // 瀏覽器不支援推播就整列不顯示（例如 iPhone 沒有「加入主畫面」時）
  const supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  if (!supported) return;

  const statusText = row.querySelector("[data-push-status]");
  const button = row.querySelector("[data-push-toggle]");
  const vapidKey = row.dataset.vapidKey || "";
  const csrfToken = document.body.dataset.csrfToken || "";
  row.hidden = false;

  // 公鑰是 base64url 文字，subscribe() 要的是位元組陣列（Uint8Array），這裡轉換
  function keyToBytes(base64url) {
    const padding = "=".repeat((4 - (base64url.length % 4)) % 4);
    const base64 = (base64url + padding).replace(/-/g, "+").replace(/_/g, "/");
    const raw = window.atob(base64);
    return Uint8Array.from(raw, (char) => char.charCodeAt(0));
  }

  // 把訂閱資料送到伺服器（和其他表單一樣帶 csrf_token）
  async function postSubscription(url, subscription) {
    const json = subscription.toJSON();
    const body = new URLSearchParams();
    body.set("csrf_token", csrfToken);
    body.set("endpoint", json.endpoint || "");
    body.set("p256dh", (json.keys && json.keys.p256dh) || "");
    body.set("auth", (json.keys && json.keys.auth) || "");
    const response = await fetch(url, { method: "POST", body });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) throw new Error(data.message || t("設定失敗，請稍後再試。"));
  }

  // 依目前狀態更新文字和按鈕
  function render(state, message) {
    button.disabled = false;
    button.hidden = false;
    row.dataset.state = state;   // 記下目前狀態，按按鈕時用來判斷要開還是關
    if (state === "on") {
      statusText.textContent = message || t("已開啟");
      button.textContent = t("關閉|通知開關");
    } else if (state === "denied") {
      // 使用者封鎖過通知：網頁沒辦法再跳出詢問視窗，只能請他到系統設定打開
      statusText.textContent = message || t("已封鎖，請到手機設定允許通知");
      button.hidden = true;
    } else {
      statusText.textContent = message || t("未開啟");
      button.textContent = t("開啟|通知開關");
    }
  }

  async function currentSubscription() {
    const registration = await navigator.serviceWorker.ready;
    return registration.pushManager.getSubscription();
  }

  async function turnOn() {
    // 一定要等使用者按按鈕才問權限，瀏覽器才不會把我們當成騷擾
    const permission = await Notification.requestPermission();
    if (permission !== "granted") {
      render(permission === "denied" ? "denied" : "off");
      return;
    }
    const registration = await navigator.serviceWorker.ready;
    let subscription = await registration.pushManager.getSubscription();
    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,   // 承諾每次推播都會顯示通知（瀏覽器規定一定要 true）
        applicationServerKey: keyToBytes(vapidKey),
      });
    }
    await postSubscription("/api/push/subscribe", subscription);
    render("on");
  }

  async function turnOff() {
    const subscription = await currentSubscription();
    if (subscription) {
      // 先告訴伺服器刪掉，再在瀏覽器取消；伺服器失敗也照樣取消，之後推播服務會回報失效
      await postSubscription("/api/push/unsubscribe", subscription).catch(() => {});
      await subscription.unsubscribe();
    }
    render("off");
  }

  button.addEventListener("click", async () => {
    const wasOn = row.dataset.state === "on";
    button.disabled = true;
    statusText.textContent = t("設定中…");
    try {
      if (wasOn) await turnOff();
      else await turnOn();
    } catch (error) {
      render(wasOn ? "on" : "off", error.message || t("設定失敗，請稍後再試。"));
    }
  });

  // 進頁面時顯示目前狀態。已開啟的話順便再送一次訂閱資料：
  // 換了帳號、換了語言，或伺服器那筆被刪掉時，都會更新成現在的狀態
  (async () => {
    if (Notification.permission === "denied") {
      render("denied");
      return;
    }
    try {
      const subscription = await currentSubscription();
      if (subscription && Notification.permission === "granted") {
        render("on");
        await postSubscription("/api/push/subscribe", subscription);
      } else {
        render("off");
      }
    } catch (error) {
      render("off");
    }
  })();
})();
