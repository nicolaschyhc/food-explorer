/*
  3D 校園地圖（/map 頁面）：用 MapLibre GL JS 畫出可以旋轉、傾斜的地圖，再把店家畫成圓點。

  主要流程：
  1. 檢查瀏覽器能不能畫 3D（WebGL）。不行 → 顯示提示和回店家列表的連結，到此為止。
  2. 建立地圖：底圖用 OpenFreeMap 的 Liberty 樣式，一開始傾斜 50 度。
  3. 底圖載入完成後：藏掉多餘的標籤、把顏色換成下面 COLORS 裡的柔和配色。
  4. 跟 Flask 要店家資料（/api/shops，GeoJSON 格式），把視角移到店家範圍，並限制不能拖太遠。
  5. 把店家畫成「圓點圖層」，點圓點跳出小視窗（店名、類別、營業狀態、店家頁連結）。

  注意：static/map.js 是另一支程式（其他頁面用的 Leaflet 小地圖），跟這支無關。
*/

// ============ 所有顏色集中在這裡：之後照 Figma 改，只要動這個物件 ============
const COLORS = {
  // 底圖
  background: "#F7F3EC",    // 地面
  park: "#DCEBCF",          // 公園、草地、樹林
  school: "#F1ECDD",        // 校園範圍
  water: "#BFD8EE",         // 湖、河
  road: "#FFFFFF",          // 道路
  roadCasing: "#E6DED2",    // 道路的外框線
  roadName: "#8A8378",      // 道路名稱文字
  roadNameHalo: "#FFFFFF",  // 道路名稱外圍的白邊（讓字在任何底色上都看得清楚）
  // 建築
  building: "#E3D9CB",      // 建築（3D 立體和遠看時的平面都用這個）
  // 店家圓點
  shopOpen: "#FF896E",      // 營業中（跟網站主色一樣）
  shopClosed: "#A8A8A8",    // 休息中
  shopUnknown: "#F2C14E",   // 營業時間資料不足
  shopStroke: "#FFFFFF",    // 圓點外框
};
// ==========================================================================

// 其他可以調整的數字
const STYLE_URL = "https://tiles.openfreemap.org/styles/liberty";
const START_PITCH = 50;        // 一開始的傾斜角度（0 = 正上方往下看）
const FIT_PADDING = 40;        // 視角對準店家範圍時，四周留的空白（像素）
const MAX_BOUNDS_MARGIN = 0.01; // 可以拖動的範圍：在店家範圍外再多留多少度（0.01 度約 1 公里）

const STATUS_TEXT = { true: "營業中", false: "休息中", null: "營業時間未知" };

(function () {
  const mapEl = document.getElementById("campus-map");
  const fallbackEl = document.getElementById("map-fallback");

  // 畫不出地圖時：藏起地圖框，顯示提示文字（文字可以換成不同原因）
  function showFallback(message) {
    mapEl.hidden = true;
    if (message) document.getElementById("map-fallback-text").textContent = message;
    fallbackEl.hidden = false;
  }

  // ---------- 1. 檢查 WebGL ----------
  // 新觀念：WebGL 是瀏覽器用顯示卡畫圖的功能，3D 地圖靠它。
  // 做法：偷偷建一個 <canvas>（畫布），試著跟它要 WebGL；要不到就是不支援。
  function supportsWebGL() {
    try {
      const canvas = document.createElement("canvas");
      return !!(canvas.getContext("webgl2") || canvas.getContext("webgl"));
    } catch (e) {
      return false;
    }
  }

  if (typeof maplibregl === "undefined") {   // CDN 沒載到（例如沒網路）
    showFallback("地圖程式載入失敗，請檢查網路連線後重新整理。");
    return;
  }
  if (!supportsWebGL()) {
    showFallback();   // 用 map.html 裡預設的「不支援 WebGL」文字
    return;
  }

  // 先開始跟 Flask 要店家資料，不用等地圖載完（兩件事同時進行，比較快）
  // 新觀念：fetch 回傳 Promise，代表「之後才會有結果」，用 .then 接著處理
  const shopsPromise = fetch("/api/shops").then(function (res) {
    if (!res.ok) throw new Error("server");
    return res.json();
  });

  // ---------- 2. 建立地圖 ----------
  const map = new maplibregl.Map({
    container: mapEl,
    style: STYLE_URL,
    center: [120.994, 24.792],   // 先放在兩個校區中間，拿到店家資料後會再調整
    zoom: 15,
    pitch: START_PITCH,
    maxPitch: 70,
    attributionControl: { compact: true },   // 右下角的來源標示（OpenFreeMap、OpenStreetMap），一定要保留
  });
  // 右上角：縮放按鈕 + 指北針（按指北針會轉回正北、取消傾斜）
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");

  // ---------- 3. 底圖載入後：調整樣式 ----------
  // 每個圖層都有自己的 id（例如 "water"、"building-3d"），用 id 找到它再改顏色
  function setPaint(layerId, property, value) {
    if (map.getLayer(layerId)) map.setPaintProperty(layerId, property, value);
  }

  function restyleBaseMap() {
    for (const layer of map.getStyle().layers) {
      const id = layer.id;

      // 文字、圖示類（symbol）的圖層：只留道路名稱，其他（地名、商店、公車站…）全部藏起來
      if (layer.type === "symbol") {
        if (id.startsWith("highway-name")) {
          map.setLayoutProperty(id, "text-field", ["get", "name"]);   // 只顯示中文路名（原本是中英並列）
          setPaint(id, "text-color", COLORS.roadName);
          setPaint(id, "text-halo-color", COLORS.roadNameHalo);
        } else {
          map.setLayoutProperty(id, "visibility", "none");
        }
        continue;
      }

      // 道路（road_、bridge_、tunnel_ 開頭的線，鐵路除外）：外框線一個顏色、路面一個顏色
      if (layer.type === "line" && /^(road|bridge|tunnel)_/.test(id) && !id.includes("rail")) {
        setPaint(id, "line-color", id.includes("casing") ? COLORS.roadCasing : COLORS.road);
      }
    }

    setPaint("background", "background-color", COLORS.background);
    setPaint("park", "fill-color", COLORS.park);
    setPaint("park_outline", "line-opacity", 0);
    setPaint("landcover_grass", "fill-color", COLORS.park);
    setPaint("landcover_wood", "fill-color", COLORS.park);
    setPaint("landuse_school", "fill-color", COLORS.school);
    setPaint("water", "fill-color", COLORS.water);
    setPaint("building", "fill-color", COLORS.building);           // 遠看時的平面建築
    setPaint("building-3d", "fill-extrusion-color", COLORS.building); // 近看時的 3D 建築（高度沿用底圖資料）
    setPaint("building-3d", "fill-extrusion-opacity", 0.9);
  }

  // ---------- 4 & 5. 拿到店家資料後：調整視角、畫圓點 ----------
  function addShops(geojson) {
    const [west, south, east, north] = geojson.bbox;   // Flask 算好的範圍（店家 + 兩個校區）

    // 視角移到這個範圍，保持傾斜。duration: 0 = 直接跳過去，不播動畫
    map.fitBounds([[west, south], [east, north]], {
      padding: FIT_PADDING, pitch: START_PITCH, duration: 0,
    });
    // 限制可以拖動的範圍：範圍外再多留一點邊
    map.setMaxBounds([
      [west - MAX_BOUNDS_MARGIN, south - MAX_BOUNDS_MARGIN],
      [east + MAX_BOUNDS_MARGIN, north + MAX_BOUNDS_MARGIN],
    ]);

    // 新觀念：source（資料來源）和 layer（圖層）是分開的。
    // source 只存資料；layer 決定「這些資料要畫成什麼樣子」。同一份資料可以畫成好幾個圖層。
    map.addSource("shops", { type: "geojson", data: geojson });
    map.addLayer({
      id: "shops",
      type: "circle",   // 每間店畫一個圓點（全部店家一個圖層，比每間店一個 HTML 標記快很多）
      source: "shops",
      paint: {
        "circle-radius": 8,
        // 依營業狀態選顏色："match" 像 if / else：open 是 "true" 用橘色、"false" 用灰色、其他（未知）用黃色
        "circle-color": [
          "match", ["to-string", ["get", "open"]],
          "true", COLORS.shopOpen,
          "false", COLORS.shopClosed,
          COLORS.shopUnknown,
        ],
        "circle-stroke-color": COLORS.shopStroke,
        "circle-stroke-width": 2,
        "circle-pitch-alignment": "viewport",   // 地圖傾斜時，圓點仍然是正圓，不會被壓扁
      },
    });
  }

  // 點圓點時跳出的小視窗內容
  // 用 createElement + textContent 組畫面，而不是把店名直接拼進 HTML 字串：
  // 店名裡就算有 < > 之類的符號，也只會被當成文字，不會變成網頁程式碼（比較安全）
  function popupContent(shops) {
    const box = document.createElement("div");
    box.className = "map-popup";
    for (const p of shops) {
      const item = document.createElement("div");
      item.className = "map-popup-item";

      const name = document.createElement("strong");
      name.textContent = p.name;
      const info = document.createElement("div");
      info.className = "caption";
      info.textContent = (p.category ? p.category + "｜" : "") + STATUS_TEXT[p.open];
      const link = document.createElement("a");
      link.href = "/shop/" + p.id;
      link.textContent = "看店家 →";

      item.append(name, info, link);
      box.append(item);
    }
    return box;
  }

  map.on("click", "shops", function (e) {
    // e.features = 點到的位置上「所有」圓點。好幾間店座標一樣（例如都在小吃部）時，全部列出來
    const seen = new Set();
    const shops = [];
    for (const f of e.features) {
      const p = f.properties;
      if (seen.has(p.id)) continue;   // 同一間店可能被回傳兩次，跳過重複的
      seen.add(p.id);
      // 沒有值的欄位（營業狀態未知）在這裡可能變成 undefined 或字串，統一轉成 true / false / null
      shops.push({ id: p.id, name: p.name, category: p.category,
                   open: p.open === true || p.open === "true" ? true
                       : p.open === false || p.open === "false" ? false : null });
    }
    new maplibregl.Popup({ maxWidth: "260px" })
      .setLngLat(e.features[0].geometry.coordinates)
      .setDOMContent(popupContent(shops))
      .addTo(map);
  });
  // 電腦版：滑鼠移到圓點上變成手指，提示「可以點」
  map.on("mouseenter", "shops", function () { map.getCanvas().style.cursor = "pointer"; });
  map.on("mouseleave", "shops", function () { map.getCanvas().style.cursor = ""; });

  // "load" = 底圖樣式下載完成，這時才能改顏色、加圖層
  map.on("load", function () {
    restyleBaseMap();
    shopsPromise
      .then(addShops)
      .catch(function () {
        showFallback("暫時讀不到店家資料，請檢查網路連線後重新整理。");
      });
  });
})();
