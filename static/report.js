/*
  回報表單和評論表單的小功能（templates/report_*.html、review.html 會載入）：

  1. 離線時擋下送出：
     表單加了 data-offline-check 的，按送出時先看 navigator.onLine（瀏覽器知不知道自己有沒有網路）。
     沒網路就不送，顯示「目前離線，請連線後再送」，填好的內容也還在畫面上。
     為什麼要自己擋？送出表單是 POST，static/sw.js 不處理 POST，離線時會跳出瀏覽器自己的錯誤頁，填的字就不見了。
     限制：連著 Wi-Fi 但 Wi-Fi 本身沒網路時，瀏覽器會以為有網路，這種情況擋不到。

  2. 店家資料回報選「營業時間」時，顯示格式提示（data-hours-hint）。
*/
(function () {
  document.querySelectorAll("form[data-offline-check]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      const status = form.querySelector("[data-offline-status]");
      if (!navigator.onLine) {
        event.preventDefault();   // 取消這次送出
        if (status) status.textContent = t("目前離線，請連線後再送");
        return;
      }
      if (status) status.textContent = "";
      // 送出後把按鈕變灰，避免連按好幾次送出好幾筆
      const button = form.querySelector('[type="submit"]');
      if (button) button.disabled = true;
    });
  });

  // 從別的頁面按「上一頁」回來時，瀏覽器可能直接拿出之前的畫面（按鈕還是灰的），這時把按鈕恢復
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form[data-offline-check] [type='submit']").forEach(function (b) {
      b.disabled = false;
    });
  });

  const select = document.querySelector("[data-field-select]");
  const hint = document.querySelector("[data-hours-hint]");
  if (select && hint) {
    select.addEventListener("change", function () {
      hint.hidden = select.value !== "營業時間";
    });
  }
})();
