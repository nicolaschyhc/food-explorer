/*
  幫我推薦（店家資訊頁的「✨ 幫我推薦」按鈕）

  流程：選模式 → 按按鈕 → 試著取得位置 → POST 給 Flask 的 /info/recommend
        → 拿回依推薦分數排好的卡片 HTML → 換進頁面（data-target 指定的 <div>）

  位置拿不到也照樣推薦，只是分數不算距離（Flask 會回傳提示文字）。
  定位用 geo.js 的 window.FoodGeo.getPosition()，寫法跟 wheel.js 一樣用 async / await。
*/
(function () {
  function showStatus(text) {
    const status = document.getElementById("rec-status");
    status.textContent = text;
    status.hidden = !text;
  }

  async function recommendShops() {
    const btn = document.getElementById("rec-btn");
    const panel = document.getElementById("rec-panel");
    const target = document.getElementById(btn.dataset.target);
    // 找出四個模式裡被選到的那一個（:checked = 被選到的 radio）
    const checked = panel.querySelector('input[name="mode"]:checked');
    const mode = checked ? checked.value : "balanced";
    const modeName = checked ? checked.parentElement.querySelector(".mode-name").textContent : "平衡";
    btn.disabled = true;

    try {
      showStatus("正在取得你的位置…");
      let position = null;
      try {
        position = await window.FoodGeo.getPosition();
        if (window.FoodMap) window.FoodMap.setUserPosition(position.lat, position.lon);
      } catch (reason) {
        position = null;
      }

      showStatus("正在計算推薦分數…");
      let data;
      try {
        // location.search：網址上目前的篩選條件（關鍵字、類別、預算…），只從這些店裡推薦
        const response = await fetch(btn.dataset.url + window.location.search, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(Object.assign({ mode: mode }, position || {})),
        });
        if (!response.ok) throw new Error("server");
        data = await response.json();
      } catch (error) {
        showStatus("推薦失敗，請檢查網路連線後再試一次。");
        return;
      }

      target.innerHTML = data.html;
      try { if (window.FoodMap) window.FoodMap.initMaps(); } catch (e) {}
      if (data.total) {
        showStatus("已用「" + modeName + "」模式排序，分數越高越推薦。" + (data.note ? " " + data.note : ""));
        target.scrollIntoView({ behavior: "smooth", block: "start" });
      } else {
        showStatus(data.note);
      }
    } finally {
      btn.disabled = false;
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    const btn = document.getElementById("rec-btn");
    if (btn) btn.addEventListener("click", recommendShops);
  });
})();
