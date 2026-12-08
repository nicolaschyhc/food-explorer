/*
  3D 校園地圖（/map 頁面）：用 MapLibre GL JS 畫出可以旋轉、傾斜的地圖，再把店家畫成圓點。

  主要流程：
  1. 檢查瀏覽器能不能畫 3D（WebGL）。不行 → 顯示提示和回店家列表的連結，到此為止。
  2. 建立地圖：底圖用 OpenFreeMap 的 Liberty 樣式，一開始傾斜 50 度。
  3. 底圖載入完成後：藏掉多餘的標籤、把顏色換成下面 COLORS 裡的柔和配色。
  4. 跟 Flask 要店家資料（/api/shops，GeoJSON 格式），把視角移到店家範圍，並限制不能拖太遠。
  5. 把店家畫成「圓點圖層」，點圓點跳出小視窗（店名、類別、營業狀態、店家頁連結）。
  6.（第 2 階段）找出每間店在哪棟建築（point-in-polygon），把有店家的建築塗成強調色；
     static/campus_buildings.geojson 存在時，裡面的建築優先使用。
  7.（第 3 階段）排版與整合：
     - 店家抽屜：手機是底部抽屜（收起／半開／全開），電腦是左側欄。點建築 → 只列這棟的店。
     - 篩選：「營業中」＋ 類別（可多選）。圓點、建築顏色、抽屜清單三個都從 refresh() 一起更新。
     - 我的位置：重用 static/geo.js 的定位（window.FoodGeo），畫藍點，清單依距離排序。
       位置只在瀏覽器裡用，不會傳給伺服器、也不會存起來。
     - 重設視角：回到一開始的範圍和傾斜角度。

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
  buildingWithShop: "#FFB39E", // 有店家的建築（強調色）
  // 店家圓點
  shopOpen: "#FF896E",      // 營業中（跟網站主色一樣）
  shopClosed: "#A8A8A8",    // 休息中
  shopUnknown: "#F2C14E",   // 營業時間資料不足
  shopStroke: "#FFFFFF",    // 圓點外框
  // 我的位置
  me: "#1a73e8",            // 藍點和誤差圓圈（跟其他頁面 Leaflet 地圖的藍點同一個藍色）
};
// ==========================================================================

// 其他可以調整的數字
const STYLE_URL = "https://tiles.openfreemap.org/styles/liberty";
const START_PITCH = 50;        // 一開始的傾斜角度（0 = 正上方往下看）
const FIT_PADDING = 40;        // 視角對準店家範圍時，四周留的空白（像素）
const MAX_BOUNDS_MARGIN = 0.01; // 可以拖動的範圍：在店家範圍外再多留多少度（0.01 度約 1 公里）

const STATUS_TEXT = { true: "營業中", false: "休息中", null: "營業時間未知" };

// 第 2 階段：建築互動用的設定
const CUSTOM_BUILDINGS_URL = "/static/campus_buildings.geojson"; // 自己畫的建築（可有可無）
const BUILDING_MIN_ZOOM = 14;     // 底圖的 3D 建築從 zoom 14 才出現，強調圖層也一樣
const DEFAULT_HEIGHT = 10;        // 建築沒有高度資料時，當作 10 公尺
const HEIGHT_BUMP = 0.5;          // 強調的建築比底圖那棟高 0.5 公尺、外框放大 2%，
const SCALE_UP = 1.02;            //   剛好把底圖那棟包在裡面，兩層才不會疊在一起閃爍
const RECOMPUTE_DELAY = 300;      // 地圖停下來 300 毫秒後才重新計算（拖動時不要一直算）

// 第 3 階段：抽屜、定位用的設定
// 抽屜三段的高度：要跟 static/style.css 的 .drawer.collapsed / .half / .full 一致
const DRAWER_COLLAPSED_PX = 64;   // 收起：只露出標題列
const DRAWER_HALF = 0.45;         // 半開：螢幕高度的 45%
const DRAWER_FULL = 0.85;         // 全開：螢幕高度的 85%
const DRAWER_TOP_GAP = 90;        // 全開時上方至少留 90px（矮螢幕不會整個蓋滿）
const DRAG_THRESHOLD = 5;         // 手指移動不到 5px 當成「點一下」，超過才算拖曳
const DESKTOP_QUERY = "(min-width: 768px)";   // 要跟 style.css 電腦版的 media query 一樣
// 步行時間：跟店家頁同一套算法（utils.py 的 WALK_M_PER_MIN、DETOUR_FACTOR），改的話兩邊一起改
const WALK_M_PER_MIN = 80;        // 每分鐘走 80 公尺
const DETOUR_FACTOR = 1.3;        // 繞路係數：實際走的路比直線長
const LOCATE_ZOOM = 17;           // 按「我的位置」後放大到 zoom 17
const TOAST_MS = 4000;            // 提示文字顯示 4 秒

(function () {
  const mapEl = document.getElementById("campus-map");
  const fallbackEl = document.getElementById("map-fallback");

  // 畫不出地圖時：藏起地圖、抽屜和篩選列，顯示提示文字（文字可以換成不同原因）
  function showFallback(message) {
    document.getElementById("map-wrap").hidden = true;
    document.getElementById("map-filters").hidden = true;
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
  let startBounds = null;   // 一開始的視角範圍 [[西, 南], [東, 北]]

  function addShops(geojson) {
    const [west, south, east, north] = geojson.bbox;   // Flask 算好的範圍（店家 + 兩個校區）
    startBounds = [[west, south], [east, north]];       // 記下來，「重設視角」要回到這裡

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

  // ==================== 第 2 階段：建築互動 ====================
  // 流程：找出每間店落在哪棟建築 → 把「有店家的建築」複製到新圖層、塗強調色 → 點建築打開抽屜（第 3 階段）

  // ---------- point-in-polygon：判斷一個點在不在多邊形裡 ----------
  // 方法叫「射線法」：從這個點往右邊（經度變大的方向）畫一條無限長的水平線，
  // 數它穿過多邊形的邊幾次。奇數次 → 在裡面；偶數次（包含 0 次）→ 在外面。
  // 想像從屋內往外走，一定要穿過牆 1 次（或 3 次、5 次…）；從屋外走，穿進去又穿出來，一定是偶數次。
  //
  // polygon 是 GeoJSON 的格式：[外框, 洞1, 洞2, ...]，每一圈都是 [[經度, 緯度], ...]
  // 有中庭（洞）的建築也不用特別處理：點在洞裡時，會多穿過洞的邊一次，次數變偶數，自然算「外面」。
  function pointInPolygon(point, polygon) {
    const x = point[0], y = point[1];
    let inside = false;
    for (const ring of polygon) {
      // 一條一條邊檢查：邊的兩端是 ring[j] → ring[i]（j 是 i 的前一個點，第一個點的前一個是最後一個點）
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const xi = ring[i][0], yi = ring[i][1];
        const xj = ring[j][0], yj = ring[j][1];
        // 條件 1：這條邊要「跨過」點的高度（一端在點上面、一端在下面），水平線才可能碰到它
        // 條件 2：算出水平線碰到這條邊的位置（交點的經度），交點要在點的右邊
        const crosses = (yi > y) !== (yj > y) &&
                        x < (xj - xi) * (y - yi) / (yj - yi) + xi;
        if (crosses) inside = !inside;   // 每穿過一次，就「裡面 ↔ 外面」切換一次
      }
    }
    return inside;
  }

  // Polygon 和 MultiPolygon（一棟建築由好幾塊組成）統一轉成「多邊形的陣列」，後面比較好處理
  function polygonsOf(geometry) {
    if (!geometry) return [];
    if (geometry.type === "Polygon") return [geometry.coordinates];
    if (geometry.type === "MultiPolygon") return geometry.coordinates;
    return [];
  }

  // 點在不在這些多邊形的任何一個裡面
  function pointInAny(point, polygons) {
    return polygons.some(function (poly) { return pointInPolygon(point, poly); });
  }

  // 一個多邊形的外框範圍 [最小經度, 最小緯度, 最大經度, 最大緯度]
  // 先用「範圍有沒有重疊」快速排除離很遠的建築，才不用每棟都跑 pointInPolygon（比較快）
  function bboxOf(polygon) {
    const b = [Infinity, Infinity, -Infinity, -Infinity];
    for (const c of polygon[0]) {
      if (c[0] < b[0]) b[0] = c[0];
      if (c[1] < b[1]) b[1] = c[1];
      if (c[0] > b[2]) b[2] = c[0];
      if (c[1] > b[3]) b[3] = c[1];
    }
    return b;
  }
  function bboxHas(b, p) { return p[0] >= b[0] && p[0] <= b[2] && p[1] >= b[1] && p[1] <= b[3]; }
  function bboxesOverlap(a, b) { return a[0] <= b[2] && b[0] <= a[2] && a[1] <= b[3] && b[1] <= a[3]; }

  // 一群名字裡出現最多次的那個（空白的不算）；同票時用先出現的
  function mostCommon(names) {
    const counts = new Map();   // 新觀念：Map 像字典，記「名字 → 出現幾次」
    let best = "", bestCount = 0;
    for (const n of names) {
      if (!n) continue;
      const c = (counts.get(n) || 0) + 1;
      counts.set(n, c);
      if (c > bestCount) { best = n; bestCount = c; }
    }
    return best;
  }

  // ---------- 底圖的建築：拆成一塊一塊的多邊形 ----------
  // 注意：底圖的一個 feature「不等於」一棟建築！OpenFreeMap 會把同一張圖磚裡、高度相同的建築
  // 合併成一個 MultiPolygon（實測一個 feature 裡有 700 多棟），所以 feature.id 不能拿來分辨建築。
  // 真正的「一棟」是 MultiPolygon 裡的「一個多邊形」→ 這裡把它們全部拆開，每塊記下來自哪張圖磚。
  function osmPieces(features) {
    // 只用最清楚的那一層圖磚（zoom 最大的）；地圖剛縮放時，可能還留著舊的、比較粗略的圖磚
    let maxZ = -1;
    for (const f of features) if (f.tile && f.tile.z > maxZ) maxZ = f.tile.z;

    const pieces = [];
    for (const f of features) {
      if (f.tile && f.tile.z !== maxZ) continue;
      const height = Number(f.properties.render_height) || DEFAULT_HEIGHT;
      const base = Number(f.properties.render_min_height) || 0;
      const tile = f.tile ? f.tile.x + "/" + f.tile.y : "";
      for (const poly of polygonsOf(f.geometry)) {
        pieces.push({ polygon: poly, bbox: bboxOf(poly), tile: tile, height: height, base: base });
      }
    }
    return pieces;
  }

  // ---------- 被圖磚邊界切開的建築：判斷兩塊是不是同一棟 ----------
  // 新觀念：底圖是一格一格的「圖磚」，跨過邊界的建築會被切成兩塊，分別放在兩張圖磚裡。
  // 每張圖磚會往外多畫一小條（叫 buffer），所以同一棟的兩塊會「稍微重疊」。
  // 判斷方式：來自「不同圖磚」、高度一樣，而且其中一塊的某個頂點落在另一塊「裡面」→ 同一棟。
  // （兩塊剛好共用的頂點不算，避免「牆貼著牆」的兩棟隔壁建築被誤認成同一棟）
  function samePiece(a, b) {
    if (a.tile === b.tile) return false;   // 同一張圖磚裡的兩塊，本來就是不同棟
    if (a.height !== b.height || a.base !== b.base) return false;
    if (!bboxesOverlap(a.bbox, b.bbox)) return false;
    return hasVertexInside(a.polygon, b.polygon) || hasVertexInside(b.polygon, a.polygon);
  }
  function hasVertexInside(polyA, polyB) {
    const bVertices = new Set(polyB[0].map(function (c) { return c[0] + "," + c[1]; }));
    return polyA[0].some(function (c) {
      return !bVertices.has(c[0] + "," + c[1]) && pointInPolygon(c, polyB);
    });
  }

  // 從「店家所在的那一塊」出發，把相連的其他塊一個一個找進來（可能跨 2～4 張圖磚）
  // 回傳這棟建築所有塊的編號（在 pieces 陣列裡的位置）
  function collectBuilding(startIndex, pieces) {
    const found = [startIndex];
    for (let k = 0; k < found.length; k++) {   // found 會一邊找一邊變長，直到找不到新的
      const cur = pieces[found[k]];
      pieces.forEach(function (other, i) {
        if (!found.includes(i) && samePiece(cur, other)) found.push(i);
      });
    }
    return found;
  }

  // 把建築的外框以中心為準放大一點點（SCALE_UP 倍）。
  // 原因：新圖層的建築和底圖那棟形狀一模一樣時，兩面牆疊在同一個位置，畫面會一直閃（叫 z-fighting）。
  // 放大一點點、再高一點點，強調色的建築就剛好把底圖那棟「包」在裡面。
  function scalePolygons(polygons, factor) {
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const poly of polygons) for (const c of poly[0]) {
      minX = Math.min(minX, c[0]); minY = Math.min(minY, c[1]);
      maxX = Math.max(maxX, c[0]); maxY = Math.max(maxY, c[1]);
    }
    const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
    return polygons.map(function (poly) {
      return poly.map(function (ring) {
        return ring.map(function (c) { return [cx + (c[0] - cx) * factor, cy + (c[1] - cy) * factor]; });
      });
    });
  }

  // ---------- 讀自訂建築檔 static/campus_buildings.geojson（可有可無） ----------
  // 讀不到、格式錯誤 → 只在 console 印警告，回傳空陣列，地圖照常用 OSM 的建築
  function loadCustomBuildings() {
    return fetch(CUSTOM_BUILDINGS_URL)
      .then(function (res) {
        if (res.status === 404) return null;                 // 沒有這個檔案：正常情況，不用警告
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();                                   // 不是正確的 JSON 會在這裡出錯 → 跳到 catch
      })
      .then(function (data) {
        if (data === null) return [];
        if (!data || !Array.isArray(data.features)) throw new Error("不是 GeoJSON FeatureCollection");
        const result = [];
        data.features.forEach(function (f, i) {
          const polygons = polygonsOf(f && f.geometry);
          if (!polygons.length) {
            console.warn("campus_buildings.geojson 第 " + (i + 1) + " 個建築不是 Polygon / MultiPolygon，略過");
            return;
          }
          const props = f.properties || {};
          result.push({
            key: "custom-" + i,
            name: props.name ? String(props.name) : "",
            height: Number(props.height) || DEFAULT_HEIGHT,
            base: 0,
            polygons: polygons,
          });
        });
        return result;
      })
      .catch(function (err) {
        console.warn("campus_buildings.geojson 讀取失敗，改用 OSM 建築：", err);
        return [];
      });
  }

  // ---------- 計算：每間店在哪棟、哪些建築要強調 ----------
  let shopFeatures = [];          // 店家資料（/api/shops 的 features）
  let customBuildings = [];       // 自訂建築（沒有檔案就是空陣列）
  let buildingInfo = new Map();   // 建築 key → { name, polygons, height, base, shops }（shops = 裡面「所有」店家）
  let recomputeTimer = null;

  function recomputeBuildings() {
    // zoom 14 以下的圖磚，小建築會被合併、簡化，算出來不準；那時候強調圖層也不顯示，所以保留上一次的結果
    if (map.getZoom() < BUILDING_MIN_ZOOM) return;

    let pieces = osmPieces(map.querySourceFeatures("openmaptiles", { sourceLayer: "building" }));
    // 自訂建築優先：中心落在自訂建築裡的 OSM 塊，不拿來比對店家（店家會對應到自訂建築）
    if (customBuildings.length) {
      pieces = pieces.filter(function (p) {
        const center = [(p.bbox[0] + p.bbox[2]) / 2, (p.bbox[1] + p.bbox[3]) / 2];
        return !customBuildings.some(function (c) { return pointInAny(center, c.polygons); });
      });
    }

    const buildings = new Map();    // 建築 key → { name(自訂建築才有), polygons, height, base, shops }
    const pieceOwner = new Map();   // 塊的編號 → 它屬於哪棟建築的 key（同一棟只要找一次）

    // 每間店：先找自訂建築，找不到再找 OSM 建築；都不在 → 這間店不屬於任何建築（只有圓點）
    for (const f of shopFeatures) {
      const pt = f.geometry.coordinates;
      let key = null;

      const custom = customBuildings.find(function (c) { return pointInAny(pt, c.polygons); });
      if (custom) {
        key = custom.key;
        if (!buildings.has(key)) {
          buildings.set(key, { name: custom.name, polygons: custom.polygons,
                               height: custom.height, base: custom.base, shops: [] });
        }
      } else {
        // 先用範圍快速篩，再用 pointInPolygon 精確判斷
        const start = pieces.findIndex(function (p) { return bboxHas(p.bbox, pt) && pointInPolygon(pt, p.polygon); });
        if (start === -1) continue;
        key = pieceOwner.get(start);
        if (!key) {
          // 第一次碰到這棟：把被圖磚切開的其他塊也找進來，全部記成同一棟
          key = "osm-" + start;
          const indexes = collectBuilding(start, pieces);
          indexes.forEach(function (i) { pieceOwner.set(i, key); });
          const polygons = indexes.map(function (i) { return pieces[i].polygon; });
          buildings.set(key, {
            name: "",
            polygons: scalePolygons(polygons, SCALE_UP),
            height: pieces[start].height + HEIGHT_BUMP,
            base: pieces[start].base,
            shops: [],
          });
        }
      }
      buildings.get(key).shops.push(f.properties);
    }

    // 記下每棟建築的外框和「裡面所有的店」。
    // 要塗哪幾棟交給 refresh() 依篩選決定 → 按篩選按鈕時不用重跑上面這些很花時間的計算
    for (const b of buildings.values()) {
      // 建築名稱：自訂建築用檔案裡的 name；其他用這棟店家的 building 欄，出現最多次的那個
      b.name = b.name || mostCommon(b.shops.map(function (s) { return s.building; }));
    }
    buildingInfo = buildings;
    refresh();
  }

  // 地圖動一下就會觸發很多次事件，用計時器「等停下來再算一次」
  // 新觀念：這種做法叫 debounce（防抖），每次觸發都把計時器重設，最後一次觸發後 300 毫秒才真的執行
  function scheduleRecompute() {
    clearTimeout(recomputeTimer);
    recomputeTimer = setTimeout(recomputeBuildings, RECOMPUTE_DELAY);
  }

  // ---------- 強調建築的圖層 ----------
  function addBuildingLayer() {
    map.addSource("shop-buildings", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addLayer({
      id: "shop-buildings",
      type: "fill-extrusion",   // 把平面的外框「往上長高」變成 3D
      source: "shop-buildings",
      minzoom: BUILDING_MIN_ZOOM,
      paint: {
        "fill-extrusion-color": COLORS.buildingWithShop,
        "fill-extrusion-height": ["get", "height"],
        "fill-extrusion-base": ["get", "base"],
        "fill-extrusion-opacity": 0.9,
      },
    }, "shops");   // 第二個參數：插在店家圓點圖層「下面」，圓點才不會被建築擋住

    map.on("moveend", scheduleRecompute);
    // 新圖磚下載完成時也要重算（剛載入、或拖到新的地方）
    map.on("sourcedata", function (e) {
      if (e.sourceId === "openmaptiles" && e.isSourceLoaded) scheduleRecompute();
    });
    scheduleRecompute();
  }

  // ==================== 第 3 階段：抽屜、篩選、我的位置 ====================
  //
  // 核心想法：所有「使用者選了什麼」都存在 state 這一個物件裡；
  // 任何東西改變（按篩選、點建築、拿到位置、建築重算完）都只做兩件事：改 state → 呼叫 refresh()。
  // refresh() 從 state 算出「符合篩選的店家」這一份清單，圓點、建築顏色、抽屜清單三個都用它來畫，
  // 所以三個一定一致，不會有「圓點篩掉了、清單還在」的情況。
  const state = {
    openOnly: false,           // 「營業中」有沒有按下去
    categories: new Set(),     // 選了哪些類別（可以多選；空的 = 沒有限制類別）
    building: null,            // 正在看哪棟建築：null = 全部店家；否則 { name, shopIds }
    userPos: null,             // 我的位置 { lat, lon, accuracy }；不知道就是 null（只放在記憶體，不存起來）
    drawer: "collapsed",       // 抽屜：collapsed 收起 / half 半開 / full 全開
  };

  const drawerEl = document.getElementById("drawer");
  const drawerHead = document.getElementById("drawer-head");
  const drawerList = document.getElementById("drawer-list");
  const drawerTitle = document.getElementById("drawer-title");
  const backBtn = document.getElementById("drawer-back");
  const wrapEl = document.getElementById("map-wrap");
  const desktopQuery = window.matchMedia(DESKTOP_QUERY);   // 新觀念：matchMedia 讓 JS 也能問「現在符不符合這個 media query」

  // ---------- 篩選 ----------
  // 一間店的類別：/api/shops 給的是「台式、便當」這種字串，拆成 ["台式", "便當"]
  function tagsOf(shop) {
    return shop.category ? shop.category.split("、") : [];
  }

  // 這間店符不符合目前的篩選（shop 是店家的 properties）
  function passesFilter(shop) {
    if (state.openOnly && shop.open !== true) return false;
    if (state.categories.size > 0) {
      // 多選：只要符合「其中一個」選到的類別就算
      const tags = tagsOf(shop);
      if (!tags.some(function (t) { return state.categories.has(t); })) return false;
    }
    return true;
  }

  // 產生篩選按鈕：「營業中」＋ 資料裡出現過的每個類別（依店家數由多到少排，不寫死）
  function buildFilters() {
    const counts = new Map();   // 類別 → 幾間店
    for (const f of shopFeatures) {
      for (const t of tagsOf(f.properties)) counts.set(t, (counts.get(t) || 0) + 1);
    }
    const tags = Array.from(counts.keys()).sort(function (a, b) {
      return counts.get(b) - counts.get(a) || a.localeCompare(b, "zh-Hant");
    });

    const row = document.getElementById("map-filters");
    row.replaceChildren(makeChip("營業中", function (on) { state.openOnly = on; }));
    for (const t of tags) {
      row.append(makeChip(t, function (on) {
        if (on) state.categories.add(t);
        else state.categories.delete(t);
      }));
    }
  }

  // 一顆可以「按下 / 放開」的篩選按鈕；onToggle 負責改 state，改完統一呼叫 refresh()
  function makeChip(text, onToggle) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn tag";
    btn.textContent = text;
    btn.setAttribute("aria-pressed", "false");   // aria-pressed：告訴螢幕閱讀器這顆按鈕現在有沒有按下
    btn.addEventListener("click", function () {
      const on = btn.getAttribute("aria-pressed") !== "true";
      btn.setAttribute("aria-pressed", String(on));
      btn.classList.toggle("primary", on);       // 按下 = 黑底白字（跟店家頁的類別按鈕一樣）
      onToggle(on);
      refresh();
    });
    return btn;
  }

  // ---------- refresh：依 state 重畫圓點、建築顏色、抽屜 ----------
  function refresh() {
    // 店家和建築圖層還沒建好（例如定位比地圖先完成）→ 先不畫，等建好後會再呼叫一次
    if (!map.getSource("shops") || !map.getSource("shop-buildings")) return;

    const visible = shopFeatures.filter(function (f) { return passesFilter(f.properties); });

    // 1. 圓點：只放符合篩選的店
    map.getSource("shops").setData({ type: "FeatureCollection", features: visible });

    // 2. 建築：裡面「至少一間店符合篩選」才塗強調色
    const buildingFeatures = [];
    for (const [key, b] of buildingInfo) {
      if (!b.shops.some(passesFilter)) continue;
      buildingFeatures.push({
        type: "Feature",
        geometry: { type: "MultiPolygon", coordinates: b.polygons },   // 外框統一存成 MultiPolygon
        properties: { key: key, height: b.height, base: b.base },
      });
    }
    map.getSource("shop-buildings").setData({ type: "FeatureCollection", features: buildingFeatures });

    // 正在看的建築，篩選後一間店都不剩 → 回到「全部店家」
    if (state.building && !visible.some(function (f) { return state.building.shopIds.has(f.properties.id); })) {
      state.building = null;
    }

    // 3. 抽屜清單
    renderDrawer(visible);
  }

  // ---------- 距離 ----------
  // Haversine 公式：在球面上算兩個經緯度之間的直線距離（公尺）。跟 utils.py 的 haversine_m 同一個公式
  function haversineM(lat1, lon1, lat2, lon2) {
    const rad = Math.PI / 180;   // 角度 → 弧度
    const dLat = (lat2 - lat1) * rad, dLon = (lon2 - lon1) * rad;
    const a = Math.sin(dLat / 2) ** 2 +
              Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
    return 2 * 6371000 * Math.asin(Math.sqrt(a));   // 6371000 = 地球半徑（公尺）
  }

  // 350 → "直線約 350 m／步行 6 分鐘"（跟店家頁 utils.distance_text 一樣的算法和格式）
  function distanceText(meters) {
    const minutes = Math.max(1, Math.ceil(meters / WALK_M_PER_MIN * DETOUR_FACTOR));
    const rounded = Math.round(meters / 10) * 10;   // 取到 10 公尺，例如 347 → 350
    const dist = rounded >= 1000 ? (meters / 1000).toFixed(1) + " km" : rounded + " m";
    return "直線約 " + dist + "／步行 " + minutes + " 分鐘";
  }

  function statusColor(open) {
    return open === true ? COLORS.shopOpen : open === false ? COLORS.shopClosed : COLORS.shopUnknown;
  }

  // ---------- 抽屜清單 ----------
  function renderDrawer(visible) {
    let list = visible;
    if (state.building) {
      list = visible.filter(function (f) { return state.building.shopIds.has(f.properties.id); });
      drawerTitle.textContent = (state.building.name || "這棟建築") + " · " + list.length + " 間";
    } else {
      drawerTitle.textContent = "全部店家 · " + list.length + " 間";
    }
    backBtn.hidden = !state.building;

    // 排序：有位置 → 由近到遠；沒有位置 → 營業中的排前面，再依店名（localeCompare 用中文的規則比較）
    const dist = new Map();   // 店家 id → 距離（公尺）
    if (state.userPos) {
      for (const f of list) {
        const [lon, lat] = f.geometry.coordinates;   // GeoJSON 是 [經度, 緯度]
        dist.set(f.properties.id, haversineM(state.userPos.lat, state.userPos.lon, lat, lon));
      }
    }
    list = list.slice().sort(function (a, b) {
      if (state.userPos) return dist.get(a.properties.id) - dist.get(b.properties.id);
      const pa = a.properties, pb = b.properties;
      if ((pa.open === true) !== (pb.open === true)) return pa.open === true ? -1 : 1;
      return pa.name.localeCompare(pb.name, "zh-Hant");
    });

    drawerList.replaceChildren();   // 清掉上一次的清單
    if (!list.length) {
      const li = document.createElement("li");
      li.className = "drawer-empty caption";
      li.textContent = "沒有符合篩選的店家";
      drawerList.append(li);
      return;
    }
    for (const f of list) {
      const s = f.properties;
      // 跟圓點小視窗一樣用 createElement + textContent，店名不會被當成網頁程式碼
      const li = document.createElement("li");
      const name = document.createElement("strong");
      name.textContent = s.name;
      const dot = document.createElement("span");
      dot.className = "status-dot";
      dot.style.background = statusColor(s.open);
      const meta = document.createElement("div");
      meta.className = "caption";
      meta.append(dot, (s.category ? s.category + "｜" : "") + STATUS_TEXT[s.open]);
      li.append(name, meta);
      if (state.userPos) {
        const d = document.createElement("div");
        d.className = "distance";
        d.textContent = distanceText(dist.get(s.id));
        li.append(d);
      }
      // 連結文字跟店家列表的按鈕同一個規則：有 Google place_id 的店，點進去看得到 Google 即時資訊
      // （校內店家通常沒有 place_id，點進去只有我們自己的評論）
      const link = document.createElement("a");
      link.href = "/shop/" + s.id;
      link.textContent = s.has_place_id ? "Google 即時資訊與評論 →" : "查看評論 →";
      li.append(link);
      drawerList.append(li);
    }
  }

  // ---------- 抽屜的三段切換 ----------
  const DRAWER_ORDER = ["collapsed", "half", "full"];

  function setDrawer(name) {
    state.drawer = name;
    drawerEl.classList.remove("collapsed", "half", "full");
    drawerEl.classList.add(name);       // 高度由 style.css 的 .drawer.collapsed / .half / .full 決定
    drawerEl.style.height = "";         // 拿掉拖曳時暫時設的高度，交回給 CSS
    updateOverlap();
  }

  // 抽屜蓋住地圖多少 px → 存進 CSS 變數 --drawer-overlap，
  // style.css 會把右下角的來源標示往上移這麼多，所以抽屜拉多高，標示都不會被擋住
  let drawerOverlap = 0;   // 抽屜蓋住地圖幾 px（「我的位置」飛過去時也會用到）
  function updateOverlap() {
    let overlap = 0;
    if (!desktopQuery.matches) {
      const m = mapEl.getBoundingClientRect();
      const d = drawerEl.getBoundingClientRect();
      // 最多算到地圖的高度（全開時抽屜比地圖還高，多出來的不算）
      overlap = Math.min(m.height, Math.max(0, Math.round(m.bottom - d.top)));
    }
    drawerOverlap = overlap;
    wrapEl.style.setProperty("--drawer-overlap", overlap + "px");
  }
  // 高度動畫跑完、視窗大小改變、手機/電腦版互換時，都重新量一次
  drawerEl.addEventListener("transitionend", updateOverlap);
  window.addEventListener("resize", updateOverlap);
  desktopQuery.addEventListener("change", function () { setDrawer(state.drawer); });

  // 拖曳：按下時記住起點 → 移動時抽屜高度跟著手指 → 放開時跳到最接近的那一段。
  // 新觀念：pointer 事件同時支援滑鼠和手指，不用分開寫 mouse 和 touch 兩套。
  // 抽屜不在地圖的框裡面，加上 style.css 的 touch-action: none，拖抽屜時地圖和頁面都不會跟著動。
  let drag = null;   // 拖曳中：{ startY, startHeight, moved }；沒在拖就是 null

  function maxDrawerHeight() {
    return Math.min(window.innerHeight * DRAWER_FULL, window.innerHeight - DRAWER_TOP_GAP);
  }

  drawerHead.addEventListener("pointerdown", function (e) {
    if (desktopQuery.matches) return;               // 電腦版是固定的左欄，不用拖
    if (e.target.closest("#drawer-back")) return;   // 按「返回」不算拖曳
    drag = { startY: e.clientY, startHeight: drawerEl.getBoundingClientRect().height, moved: false };
    drawerHead.setPointerCapture(e.pointerId);      // 手指移出標題列也繼續收到移動事件
    drawerEl.classList.add("dragging");             // 拖曳時關掉高度動畫，才會緊跟著手指
  });

  drawerHead.addEventListener("pointermove", function (e) {
    if (!drag) return;
    const dy = drag.startY - e.clientY;             // 往上拉是正的
    if (Math.abs(dy) > DRAG_THRESHOLD) drag.moved = true;
    const h = Math.min(maxDrawerHeight(), Math.max(DRAWER_COLLAPSED_PX, drag.startHeight + dy));
    drawerEl.style.height = h + "px";
    updateOverlap();
  });

  function endDrag() {
    if (!drag) return;
    drawerEl.classList.remove("dragging");
    if (!drag.moved) {
      // 幾乎沒移動 = 點一下：收起 → 半開 → 全開 → 收起
      setDrawer(DRAWER_ORDER[(DRAWER_ORDER.indexOf(state.drawer) + 1) % DRAWER_ORDER.length]);
    } else {
      // 拖曳：比較目前高度和三段的高度，跳到差最少的那一段
      const h = drawerEl.getBoundingClientRect().height;
      const targets = {
        collapsed: DRAWER_COLLAPSED_PX,
        half: window.innerHeight * DRAWER_HALF,
        full: maxDrawerHeight(),
      };
      let best = "collapsed";
      for (const name of DRAWER_ORDER) {
        if (Math.abs(targets[name] - h) < Math.abs(targets[best] - h)) best = name;
      }
      setDrawer(best);
    }
    drag = null;
  }
  drawerHead.addEventListener("pointerup", endDrag);
  drawerHead.addEventListener("pointercancel", endDrag);

  // 鍵盤：選到標題列按 Enter 或空白鍵，也可以切換
  drawerHead.addEventListener("keydown", function (e) {
    if (e.target !== drawerHead || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    setDrawer(DRAWER_ORDER[(DRAWER_ORDER.indexOf(state.drawer) + 1) % DRAWER_ORDER.length]);
  });

  // ---------- 點建築 / 返回全部 ----------
  function selectBuilding(key) {
    const info = buildingInfo.get(key);
    if (!info) return;
    // 記下這棟的名字和店家 id（不是只記 key：地圖移動後建築會重算、key 可能變，清單也不會跟著不見）
    state.building = { name: info.name, shopIds: new Set(info.shops.map(function (s) { return s.id; })) };
    refresh();
    setDrawer("half");
    drawerList.scrollTop = 0;
  }

  function showAll() {
    state.building = null;
    refresh();
    drawerList.scrollTop = 0;
  }
  backBtn.addEventListener("click", showAll);

  // 點強調的建築 → 抽屜切到半開，列出這棟的店。但如果點的地方剛好有店家圓點，交給圓點（小視窗）
  map.on("click", "shop-buildings", function (e) {
    if (map.queryRenderedFeatures(e.point, { layers: ["shops"] }).length) return;
    selectBuilding(e.features[0].properties.key);   // e.features[0] = 點到的最上面那棟
  });
  // 點地圖上空白的地方（不是圓點、也不是有店的建築）→ 回到全部店家、收起抽屜
  map.on("click", function (e) {
    if (!map.getLayer("shop-buildings")) return;   // 店家資料還沒載完，圖層還不存在，先不處理
    const hits = map.queryRenderedFeatures(e.point, { layers: ["shops", "shop-buildings"] });
    if (hits.length) return;
    if (state.building) showAll();
    setDrawer("collapsed");
  });
  map.on("mouseenter", "shop-buildings", function () { map.getCanvas().style.cursor = "pointer"; });
  map.on("mouseleave", "shop-buildings", function () { map.getCanvas().style.cursor = ""; });

  // ---------- 提示（toast） ----------
  const toastEl = document.getElementById("map-toast");
  let toastTimer = null;
  function showToast(text) {
    toastEl.textContent = text;
    toastEl.hidden = false;
    clearTimeout(toastTimer);   // 連續出現兩個提示時，從最後一個開始重新計時
    toastTimer = setTimeout(function () { toastEl.hidden = true; }, TOAST_MS);
  }

  // ---------- 我的位置 ----------
  // 誤差範圍畫成多邊形（不是用固定像素的圓點），縮放地圖時圓圈大小才會對應真實的公尺數。
  // 做法：繞著中心取 64 個點連起來，近似一個圓。
  function circlePolygon(lon, lat, meters) {
    const latR = meters / 111320;                                     // 緯度 1 度約 111.32 公里
    const lonR = meters / (111320 * Math.cos(lat * Math.PI / 180));   // 經度 1 度的長度，越靠近南北極越短
    const ring = [];
    for (let i = 0; i <= 64; i++) {   // 最後一點 = 第一點，把圈圈接起來
      const angle = (i / 64) * 2 * Math.PI;
      ring.push([lon + lonR * Math.cos(angle), lat + latR * Math.sin(angle)]);
    }
    return { type: "Polygon", coordinates: [ring] };
  }

  // 藍點和誤差圓圈共用一個 source，用 geometry-type 分成兩種畫法
  function addMeLayers() {
    map.addSource("me", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addLayer({
      id: "me-accuracy", type: "fill", source: "me",
      filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "fill-color": COLORS.me, "fill-opacity": 0.15 },
    });
    map.addLayer({
      id: "me-accuracy-line", type: "line", source: "me",
      filter: ["==", ["geometry-type"], "Polygon"],
      paint: { "line-color": COLORS.me, "line-opacity": 0.4, "line-width": 1 },
    });
    map.addLayer({
      id: "me", type: "circle", source: "me",
      filter: ["==", ["geometry-type"], "Point"],
      paint: {
        "circle-radius": 8,
        "circle-color": COLORS.me,
        "circle-stroke-color": COLORS.shopStroke,
        "circle-stroke-width": 3,
        "circle-pitch-alignment": "viewport",
      },
    });
  }

  function drawMe() {
    if (!state.userPos || !map.getSource("me")) return;
    const p = state.userPos;
    const features = [{ type: "Feature", geometry: { type: "Point", coordinates: [p.lon, p.lat] }, properties: {} }];
    if (p.accuracy > 0) {
      features.unshift({ type: "Feature", geometry: circlePolygon(p.lon, p.lat, p.accuracy), properties: {} });
    }
    map.getSource("me").setData({ type: "FeatureCollection", features: features });
  }

  // 取得位置。fly = true：使用者按了按鈕 → 地圖飛過去、失敗要提示；
  //          fly = false：進頁面時自動抓（之前已允許過）→ 只畫藍點、排序，失敗也不吵
  function locate(fly) {
    if (!window.FoodGeo) {   // geo.js 沒載到（理論上不會發生）
      if (fly) showToast("這個瀏覽器不支援定位。");
      return;
    }
    locateBtn.disabled = true;
    window.FoodGeo.getPosition()
      .then(function (pos) {
        state.userPos = pos;
        drawMe();
        refresh();   // 清單改成依距離排序、顯示距離
        if (!fly) return;
        const bounds = map.getMaxBounds();
        if (bounds && !bounds.contains([pos.lon, pos.lat])) {
          // 人在地圖範圍外（例如在家）：飛不過去，但清單一樣依距離排
          showToast("你目前在地圖範圍外，清單已依距離排序。");
          return;
        }
        // 新觀念：flyTo 會用動畫「飛」到新的位置；pitch 保持傾斜，維持 3D 的樣子。
        // offset：抽屜蓋住地圖下半部時，把藍點往上移到「還看得到的那一塊地圖」的中間
        map.flyTo({
          center: [pos.lon, pos.lat], zoom: Math.max(map.getZoom(), LOCATE_ZOOM), pitch: START_PITCH,
          offset: [0, -drawerOverlap / 2],
        });
      })
      .catch(function (reason) {
        // reason 是 geo.js 給的錯誤代碼（1 拒絕、2 抓不到、3 逾時、unsupported、insecure）
        if (fly) showToast(window.FoodGeo.ERROR_TEXT[reason] || "暫時抓不到你的位置，請稍後再試。");
      })
      .finally(function () { locateBtn.disabled = false; });
  }

  // 重設視角：回到一開始的範圍、傾斜角度，並轉回正北
  function resetView() {
    if (!startBounds) return;
    map.fitBounds(startBounds, { padding: FIT_PADDING, pitch: START_PITCH, bearing: 0 });
  }

  // ---------- 地圖右側的兩顆按鈕 ----------
  // 新觀念：MapLibre 的「控制項」（control）是一個有 onAdd / onRemove 的物件。
  // 用 addControl 放在 "top-right"，會自動排在縮放按鈕下面，不會跟右下角的來源標示搶位置。
  function makeMapButton(icon, label, onClick) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "map-btn";
    btn.textContent = icon;
    btn.title = label;                       // 電腦：滑鼠移上去顯示說明
    btn.setAttribute("aria-label", label);   // 螢幕閱讀器念出按鈕的用途
    btn.addEventListener("click", onClick);
    return btn;
  }
  const locateBtn = makeMapButton("📍", "我的位置", function () { locate(true); });
  const resetBtn = makeMapButton("↺", "重設視角", resetView);
  map.addControl({
    onAdd: function () {
      const box = document.createElement("div");
      box.className = "maplibregl-ctrl map-extra-ctrls";
      box.append(locateBtn, resetBtn);
      this._box = box;
      return box;
    },
    onRemove: function () { this._box.remove(); },
  }, "top-right");

  // "load" = 底圖樣式下載完成，這時才能改顏色、加圖層
  map.on("load", function () {
    restyleBaseMap();
    updateOverlap();
    // 店家資料和自訂建築兩個都拿到後再開始（自訂建築讀失敗會回傳空陣列，不會讓這裡失敗）
    Promise.all([shopsPromise, loadCustomBuildings()])
      .then(function (results) {
        addShops(results[0]);
        shopFeatures = results[0].features;
        customBuildings = results[1];
        addBuildingLayer();
        addMeLayers();
        buildFilters();
        refresh();
        drawMe();   // 定位可能比地圖先完成，這時補畫藍點

        // 之前已經允許過定位 → 自動抓位置（不跳詢問視窗、不移動地圖）；沒允許過就等使用者按 📍
        if (window.FoodGeo) {
          window.FoodGeo.alreadyGranted().then(function (granted) { if (granted) locate(false); });
        }
      })
      .catch(function (err) {
        console.error(err);
        showFallback("暫時讀不到店家資料，請檢查網路連線後重新整理。");
      });
  });
})();
