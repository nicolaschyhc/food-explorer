/*
  GPS 定位：用瀏覽器內建的 navigator.geolocation 取得使用者位置。

  做兩件事：
  1. 每一頁：如果使用者「之前已經允許過定位」，就在地圖上加藍點（交給 map.js）。
     （3D 地圖頁另外透過 window.FoodGeo 重用這裡的 getPosition，見檔案下方）
  2. 店家資訊頁：按「📍 依距離排序」→ 取得位置 → POST 給 Flask（/info/nearby）
     → 拿回排好序的卡片 HTML，換掉原本的卡片。

  失敗時（拒絕定位、逾時、不支援…）：卡片維持原本的順序，顯示提示文字，頁面照常運作。

  隱私：位置只放在 POST 的內容裡傳給 Flask，不放網址、不存進瀏覽器。
  sessionStorage 只記「使用者有開依距離排序」這件事（"1"），不記座標。
*/
(function () {
  const SORT_FLAG = "sortNearby";   // sessionStorage 的名字：換篩選條件後要不要自動再排一次

  // 錯誤代碼 → 給使用者看的說明（代碼是瀏覽器規定的：1 拒絕、2 抓不到、3 逾時）
  const ERROR_TEXT = {
    1: "你沒有允許定位，已維持原本排序。想開啟的話，可以到瀏覽器的網站設定把「位置」改成允許。",
    2: "暫時抓不到你的位置（可能是 GPS 訊號不好），已維持原本排序。",
    3: "定位太久沒有回應，已維持原本排序，可以再按一次試試。",
    unsupported: "這個瀏覽器不支援定位，已維持原本排序。",
    insecure: "定位只能在 https 網站使用，已維持原本排序。",
    server: "依距離排序失敗，請檢查網路連線後再試一次。",
  };

  // 取得位置。新觀念：Promise 代表「之後才會有結果」的事情，
  // 成功時呼叫 resolve（給座標），失敗時呼叫 reject（給錯誤原因）。
  function getPosition() {
    return new Promise(function (resolve, reject) {
      if (!window.isSecureContext) return reject("insecure");   // http 網站瀏覽器不給定位
      if (!("geolocation" in navigator)) return reject("unsupported");
      navigator.geolocation.getCurrentPosition(
        function (pos) {
          // 四捨五入到小數點後 4 位（約 10 公尺），排序夠用，也不會傳太精確的位置
          // accuracy：誤差大約幾公尺（3D 地圖用來畫藍點外面的誤差圓圈，不會傳給伺服器）
          resolve({
            lat: Math.round(pos.coords.latitude * 1e4) / 1e4,
            lon: Math.round(pos.coords.longitude * 1e4) / 1e4,
            accuracy: Math.round(pos.coords.accuracy),
          });
        },
        function (err) { reject(err.code); },
        // timeout：最多等 10 秒；maximumAge：1 分鐘內抓過的位置可以直接用
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
      );
    });
  }

  // 問瀏覽器「使用者之前允許過定位了嗎？」；這個問法本身不會跳出詢問視窗
  function alreadyGranted() {
    if (!navigator.permissions || !navigator.permissions.query) return Promise.resolve(false);
    return navigator.permissions.query({ name: "geolocation" })
      .then(function (result) { return result.state === "granted"; })
      .catch(function () { return false; });
  }

  function showStatus(text) {
    const status = document.getElementById("nearby-status");
    if (!status) return;
    status.textContent = text;
    status.hidden = !text;
  }

  // 依距離排序：取得位置 → POST 給 Flask → 換上新的卡片
  function sortNearby() {
    const btn = document.getElementById("nearby-btn");
    const list = document.getElementById("shop-list");
    btn.disabled = true;
    showStatus("正在取得你的位置…");

    getPosition()
      .then(function (pos) {
        if (window.FoodMap) window.FoodMap.setUserPosition(pos.lat, pos.lon);
        // location.search 是網址 ? 後面的篩選條件，原封不動帶過去，排序的範圍才會一樣
        return fetch(btn.dataset.url + window.location.search, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ lat: pos.lat, lon: pos.lon }),   // 只送排序需要的經緯度
        }).catch(function () { throw "server"; });
      })
      .then(function (response) {
        if (!response.ok) throw "server";
        return response.json();
      })
      .then(function (data) {
        list.innerHTML = data.html;                       // 換上排好序的卡片
        if (window.FoodMap) window.FoodMap.initMaps();    // 新卡片的地圖要重新畫
        try { sessionStorage.setItem(SORT_FLAG, "1"); } catch (e) {}
        showStatus("已依距離排序（直線距離，步行時間已加上繞路估計）。沒有座標的店排在最後。");
        btn.textContent = "↺ 恢復原本排序";
        btn.onclick = resetSort;
      })
      .catch(function (reason) {
        // 失敗：卡片沒動過，就是原本的順序
        try { sessionStorage.removeItem(SORT_FLAG); } catch (e) {}
        showStatus(ERROR_TEXT[reason] || ERROR_TEXT.server);
      })
      .finally(function () { btn.disabled = false; });
  }

  // 把定位用的函式和錯誤文字掛到 window 上，3D 地圖（static/map3d.js）重用同一套，不用再寫一次
  window.FoodGeo = { getPosition: getPosition, alreadyGranted: alreadyGranted, ERROR_TEXT: ERROR_TEXT };

  function resetSort() {
    try { sessionStorage.removeItem(SORT_FLAG); } catch (e) {}
    window.location.reload();   // 重新載入頁面 = 回到原本的排序
  }

  document.addEventListener("DOMContentLoaded", function () {
    const btn = document.getElementById("nearby-btn");
    if (btn) btn.onclick = sortNearby;

    alreadyGranted().then(function (granted) {
      if (!granted) return;   // 沒允許過 → 什麼都不做，等使用者自己按按鈕
      let wantSort = false;
      try { wantSort = sessionStorage.getItem(SORT_FLAG) === "1"; } catch (e) {}
      if (btn && wantSort) {
        sortNearby();         // 剛剛有開依距離排序，換了篩選條件後自動再排一次
      } else {
        getPosition()
          .then(function (pos) { if (window.FoodMap) window.FoodMap.setUserPosition(pos.lat, pos.lon); })
          .catch(function () {});   // 只是加藍點，失敗就算了，不用提示
      }
    });
  });
})();
