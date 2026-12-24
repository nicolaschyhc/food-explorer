/*
  畫地圖：找出頁面上所有 <div class="map" data-points="...">，用 Leaflet 畫成地圖。
  （以前每張地圖各有一段 <script>，現在集中在這裡，見 templates/_map.html 的說明）

  另外會在每張地圖加上「我的位置」藍點：
  - 只有使用者「已經允許過定位」才會自動加，不會一打開頁面就跳出詢問。
  - 位置只在瀏覽器裡用，不會送到伺服器。
*/
(function () {
  let userMarkerPos = null;   // 目前知道的使用者位置 [緯度, 經度]，還不知道就是 null
  let maps = [];              // 已經畫好的地圖，之後要加藍點時一張一張加

  function addUserDot(map) {
    if (!userMarkerPos) return;
    if (map._userDot) map._userDot.setLatLng(userMarkerPos);   // 已經有藍點 → 移動位置就好
    else {
      // circleMarker：圓點，大小固定（不會隨地圖縮放變大變小）
      // pane: "markerPane"：畫在跟店家標記同一層（預設會在店家標記下面，離店很近時會被蓋住、滑鼠碰不到）
      map._userDot = L.circleMarker(userMarkerPos, {
        radius: 8, color: "#fff", weight: 3, fillColor: "#1a73e8", fillOpacity: 1,
        pane: "markerPane",
      }).addTo(map)
        .bindTooltip(t("我的位置"))   // t()：static/i18n.js 的翻譯函式   // 電腦：滑鼠移上去顯示
        .bindPopup(t("我的位置"));    // 手機沒有「滑鼠移上去」，改成點一下顯示（跟店家標記一樣）
    }
  }

  // 畫出還沒畫過的地圖。卡片被換掉後（依距離排序），geo.js 會再呼叫一次
  function initMaps() {
    // 卡片被換掉時，舊地圖已經不在頁面上了，從清單拿掉
    maps = maps.filter(m => document.body.contains(m.getContainer()));
    document.querySelectorAll(".map[data-points]").forEach(function (el) {
      if (el.dataset.ready) return;          // 畫過了就跳過
      el.dataset.ready = "1";
      const points = JSON.parse(el.dataset.points);
      const map = L.map(el, { scrollWheelZoom: false });
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap",
      }).addTo(map);
      for (const p of points) {
        L.marker([p.lat, p.lon]).addTo(map).bindTooltip(p.name).bindPopup(p.name);
      }
      // 只有一間店時固定 zoom 17；多間就自動縮放到全部看得到（藍點不影響視角）
      if (points.length === 1) map.setView([points[0].lat, points[0].lon], 17);
      else map.fitBounds(points.map(p => [p.lat, p.lon]), { padding: [30, 30] });
      maps.push(map);
      addUserDot(map);
    });
  }

  // 知道使用者位置後（geo.js 會呼叫），所有地圖都加上藍點
  function setUserPosition(lat, lon) {
    userMarkerPos = [lat, lon];
    maps.forEach(addUserDot);
  }

  // 把這兩個函式掛到 window 上，geo.js 才叫得到
  window.FoodMap = { initMaps: initMaps, setUserPosition: setUserPosition };

  document.addEventListener("DOMContentLoaded", initMaps);
})();
