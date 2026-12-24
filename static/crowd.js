/*
  人潮回報：「現在人多嗎？」三顆按鈕（templates/_crowd.html）。
  載入的頁面：/info（店家卡片、「幫我推薦」的結果）、/shop/<id>。

  流程：
  1. 按「空／普通／擠」→ 用 fetch 送到 /api/crowd/<店家代號>，不整頁重新載入
  2. 成功 → 顯示「感謝回報！」，並出現「排隊大約幾分鐘？」（選填，不填也算完成）
  3. 填了分鐘數按「補填」→ 送到 /api/crowd/reports/<回報編號>/wait
  失敗時顯示伺服器回傳的原因（例如 20 分鐘內回報過、這間店目前沒營業）。

  新觀念：事件委派（event delegation）
    不是在每顆按鈕上各綁一個 click，而是在整個 document 上綁一個，
    再看「被按的是不是人潮按鈕」。好處：「幫我推薦」之後才用 JavaScript 塞進頁面的卡片，
    按鈕一樣會動，不用重新綁。

  這裡不會讀取、也不會送出使用者的位置（CLAUDE.md 的規則）。
*/
(function () {
  // t()：static/i18n.js 的翻譯函式；伺服器回傳的 message 已經是使用者的語言，不用再翻
  const OFFLINE_TEXT = t("目前離線，請連線後再送");

  // 顯示訊息；isError = true 時用紅字
  function showMessage(box, text, isError) {
    const msg = box.querySelector(".crowd-msg");
    msg.textContent = text;
    msg.classList.toggle("error", Boolean(isError));
  }

  // 送出 POST，回傳 { ok, message, data }。不管成功失敗都整理成同樣的格式，呼叫的地方比較好寫
  async function post(url, fields) {
    if (!navigator.onLine) return { ok: false, message: OFFLINE_TEXT };
    const body = new URLSearchParams(fields);
    // CSRF token 放在 <body data-csrf-token="...">（base.html），跟 rooms.js 一樣的做法
    body.set("csrf_token", document.body.dataset.csrfToken || "");
    let response;
    try {
      response = await fetch(url, { method: "POST", body: body });
    } catch (error) {
      // fetch 失敗 = 根本沒連上伺服器（斷線、伺服器關掉…）
      return { ok: false, message: navigator.onLine ? t("連不上伺服器，請稍後再試") : OFFLINE_TEXT };
    }
    let data = {};
    try {
      data = await response.json();
    } catch (error) {
      // 伺服器回的不是 JSON（例如出錯時的 HTML 頁面）
    }
    if (response.ok && data.success) return { ok: true, message: data.message, data: data };
    return { ok: false, message: data.message || t("送出失敗，請稍後再試") };
  }

  function setButtonsDisabled(box, disabled) {
    box.querySelectorAll(".crowd-btn").forEach(function (b) { b.disabled = disabled; });
  }

  // 1. 按下「空／普通／擠」
  document.addEventListener("click", async function (event) {
    const button = event.target.closest(".crowd-btn");
    if (!button) return;                       // 按的不是人潮按鈕，不處理
    const box = button.closest(".crowd");
    setButtonsDisabled(box, true);             // 送出中先變灰，避免連按送出好幾筆
    showMessage(box, t("送出中…"), false);

    const result = await post("/api/crowd/" + box.dataset.crowdShop, { level: button.dataset.level });
    if (!result.ok) {
      setButtonsDisabled(box, false);
      showMessage(box, result.message, true);
      return;
    }
    // 成功：按鈕維持灰色（20 分鐘內不能再回報同一間店），標出剛剛選的那顆
    button.classList.add("chosen");
    box.dataset.reportId = result.data.report_id;
    showMessage(box, t("{message}要的話可以補填排隊時間。", { message: result.message }), false);
    const waitForm = box.querySelector(".crowd-wait");
    waitForm.hidden = false;
  });

  // 3. 補填排隊分鐘數
  document.addEventListener("submit", async function (event) {
    const form = event.target.closest(".crowd-wait");
    if (!form) return;
    event.preventDefault();                    // 不要真的送出表單（會整頁重新載入）
    const box = form.closest(".crowd");
    const input = form.querySelector("input[name='wait_minutes']");
    if (input.value.trim() === "") {
      showMessage(box, t("沒填也沒關係，已經算回報完成了。"), false);
      return;
    }
    const submit = form.querySelector("[type='submit']");
    submit.disabled = true;
    const result = await post("/api/crowd/reports/" + box.dataset.reportId + "/wait",
                              { wait_minutes: input.value.trim() });
    if (!result.ok) {
      submit.disabled = false;
      showMessage(box, result.message, true);
      return;
    }
    form.hidden = true;
    showMessage(box, result.message, false);
  });
})();
