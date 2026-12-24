/*
  GPS 定位與距離的共用工具（每一頁都會載入，見 templates/base.html）。

  其他頁面的程式透過 window.FoodGeo 使用：
    FoodGeo.getPosition()       向瀏覽器要「現在的位置」（第一次會跳出詢問視窗）
    FoodGeo.getSavedPosition()  拿 5 分鐘內存過的位置；沒有就回傳 null（不會跳視窗）
    FoodGeo.getKnownPosition()  進頁面時用：有存過的就用存過的，沒有但「之前允許過」就自動抓
    FoodGeo.alreadyGranted()    問瀏覽器「使用者之前允許過定位了嗎？」
    FoodGeo.distanceM(...)      Haversine 公式算兩點直線距離（公尺）
    FoodGeo.walkMinutes(m)      步行大約幾分鐘
    FoodGeo.distanceText(m)     顯示用的文字：「直線約 350 m · 步行 6 分鐘」
    FoodGeo.ERROR_TEXT          定位失敗時給使用者看的說明
  目前使用的頁面：/info（static/info.js）、/map（static/map3d.js）。之後骰子頁也可以直接用。

  另外會自動做一件事：頁面上有 Leaflet 小地圖（店家卡片的地圖）時，知道位置就加上「我的位置」藍點。

  隱私：位置只在瀏覽器裡用，不會放進網址、不會傳給伺服器。
  為了「換頁不用再按一次定位」，會存在 sessionStorage（關掉分頁就消失），超過 5 分鐘就不用。
*/
(function () {
  // ---------- 可以調整的數字 ----------
  const EARTH_RADIUS_M = 6371000;      // 地球半徑（公尺）
  const WALK_M_PER_MIN = 80;           // 步行速度：每分鐘 80 公尺（約時速 4.8 公里）
  const DETOUR_FACTOR = 1.3;           // 繞路係數：實際走的路通常比直線長，時間乘上這個數字
  const SAVE_KEY = "foodGeoPosition";  // sessionStorage 裡存位置用的名字
  const SAVE_MAX_AGE_MS = 5 * 60 * 1000;   // 存起來的位置 5 分鐘內有效（毫秒）

  // 錯誤代碼 → 給使用者看的說明（代碼是瀏覽器規定的：1 拒絕、2 抓不到、3 逾時）
  // t()：static/i18n.js 的翻譯函式（base.html 讓 i18n.js 比這個檔案先載入）
  const ERROR_TEXT = {
    1: t("你沒有允許定位，已維持原本排序。想開啟的話，可以到瀏覽器的網站設定把「位置」改成允許。"),
    2: t("暫時抓不到你的位置（可能是 GPS 訊號不好），已維持原本排序。"),
    3: t("定位太久沒有回應，已維持原本排序，可以再按一次試試。"),
    unsupported: t("這個瀏覽器不支援定位，已維持原本排序。"),
    insecure: t("定位只能在 https 網站使用，已維持原本排序。"),
  };

  // ---------- 存位置／讀位置（sessionStorage） ----------
  // 新觀念：sessionStorage 是瀏覽器幫「這個分頁」存的小筆記，換頁還在，關掉分頁就清掉。
  // 只能存文字，所以用 JSON.stringify 把物件變成文字、JSON.parse 變回來。
  // 用 try 包起來：無痕模式或瀏覽器關掉儲存功能時會出錯，出錯就當作沒存。
  function savePosition(pos) {
    try {
      sessionStorage.setItem(SAVE_KEY, JSON.stringify({
        lat: pos.lat, lon: pos.lon, accuracy: pos.accuracy, time: Date.now(),
      }));
    } catch (e) {}
  }

  // 5 分鐘內存過的位置 { lat, lon, accuracy }；沒有、過期或格式不對就回傳 null
  function getSavedPosition() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(SAVE_KEY));
      if (!saved) return null;
      const age = Date.now() - saved.time;   // 存了多久（毫秒）
      if (!(age >= 0 && age <= SAVE_MAX_AGE_MS) ||
          !Number.isFinite(saved.lat) || !Number.isFinite(saved.lon)) {
        sessionStorage.removeItem(SAVE_KEY);   // 過期或壞掉的就刪掉
        return null;
      }
      return { lat: saved.lat, lon: saved.lon, accuracy: saved.accuracy };
    } catch (e) {
      return null;
    }
  }

  // ---------- 取得位置 ----------
  // 新觀念：Promise 代表「之後才會有結果」的事情，
  // 成功時呼叫 resolve（給座標），失敗時呼叫 reject（給錯誤原因）。
  // 成功時回傳 { lat, lon, accuracy }；失敗時的原因是 ERROR_TEXT 的 key（1、2、3、unsupported、insecure）
  function getPosition() {
    return new Promise(function (resolve, reject) {
      if (!window.isSecureContext) return reject("insecure");   // http 網站瀏覽器不給定位
      if (!("geolocation" in navigator)) return reject("unsupported");
      navigator.geolocation.getCurrentPosition(
        function (pos) {
          // 四捨五入到小數點後 4 位（約 10 公尺），算距離夠用，存起來的位置也不會太精確
          // accuracy：誤差大約幾公尺（3D 地圖用來畫藍點外面的誤差圓圈）
          const result = {
            lat: Math.round(pos.coords.latitude * 1e4) / 1e4,
            lon: Math.round(pos.coords.longitude * 1e4) / 1e4,
            accuracy: Math.round(pos.coords.accuracy),
          };
          savePosition(result);   // 存起來，換頁後不用再按一次
          if (window.FoodMap) window.FoodMap.setUserPosition(result.lat, result.lon);   // 小地圖的藍點跟著更新
          resolve(result);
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

  // 進頁面時「不打擾使用者」地拿位置：
  //   1. 5 分鐘內存過 → 直接用（最快，不用等 GPS）
  //   2. 沒存過，但使用者之前允許過定位 → 自動抓一次（不會跳視窗）
  //   3. 都沒有 → null，等使用者自己按定位按鈕
  // 一定成功（失敗也只是給 null），呼叫的人不用處理錯誤。
  // 同一頁有好幾個地方呼叫時，共用同一次結果（knownPromise），不會重複抓。
  let knownPromise = null;
  function getKnownPosition() {
    if (!knownPromise) {
      const saved = getSavedPosition();
      knownPromise = saved ? Promise.resolve(saved) : alreadyGranted().then(function (granted) {
        if (!granted) return null;
        return getPosition().catch(function () { return null; });
      });
    }
    return knownPromise;
  }

  // ---------- 距離 ----------
  // Haversine 公式：在球面上算兩個經緯度之間的直線距離（公尺）。
  // 新觀念：地球是圓的，不能把經緯度當成平面座標直接相減，Haversine 就是在球面上算兩點最短距離的方法。
  function distanceM(lat1, lon1, lat2, lon2) {
    const rad = Math.PI / 180;   // 角度 → 弧度
    const dLat = (lat2 - lat1) * rad, dLon = (lon2 - lon1) * rad;
    const a = Math.sin(dLat / 2) ** 2 +
              Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
    return 2 * EARTH_RADIUS_M * Math.asin(Math.sqrt(a));
  }

  // 步行分鐘數 = 直線距離 ÷ 每分鐘公尺數 × 繞路係數，無條件進位，最少 1 分鐘
  function walkMinutes(meters) {
    return Math.max(1, Math.ceil(meters / WALK_M_PER_MIN * DETOUR_FACTOR));
  }

  // 350 → "直線約 350 m · 步行 6 分鐘"；1234 → "直線約 1.2 km · 步行 21 分鐘"
  // 沒有距離（店家沒座標）回傳空字串
  function distanceText(meters) {
    if (!Number.isFinite(meters)) return "";
    const rounded = Math.round(meters / 10) * 10;   // 取到 10 公尺，例如 347 → 350
    const dist = rounded >= 1000 ? (meters / 1000).toFixed(1) + " km" : rounded + " m";
    // 整句交給 t() 翻譯，距離和分鐘數放進 {dist}、{min} 佔位符
    return t("直線約 {dist} · 步行 {min} 分鐘", { dist: dist, min: walkMinutes(meters) });
  }

  // 把函式掛到 window 上，其他 JS 檔才叫得到
  window.FoodGeo = {
    getPosition: getPosition,
    getSavedPosition: getSavedPosition,
    getKnownPosition: getKnownPosition,
    alreadyGranted: alreadyGranted,
    distanceM: distanceM,
    walkMinutes: walkMinutes,
    distanceText: distanceText,
    ERROR_TEXT: ERROR_TEXT,
  };

  // 頁面上有 Leaflet 小地圖時：知道位置就加藍點（不知道就什麼都不做，等使用者按定位）
  document.addEventListener("DOMContentLoaded", function () {
    if (!window.FoodMap || !document.querySelector(".map[data-points]")) return;
    getKnownPosition().then(function (pos) {
      if (pos) window.FoodMap.setUserPosition(pos.lat, pos.lon);
    });
  });
})();
