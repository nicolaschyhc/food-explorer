/*
  3D 校園地圖（/map 頁面）：用 MapLibre GL JS 畫出可以旋轉、傾斜的地圖，再把店家畫成圓點。

  主要流程：
  1. 檢查瀏覽器能不能畫 3D（WebGL）。不行 → 顯示提示和回店家列表的連結，到此為止。
  2. 建立地圖：底圖用 OpenFreeMap 的 Liberty 樣式，一開始傾斜 50 度。
  3. 底圖載入完成後：藏掉多餘的標籤、把顏色換成下面 COLORS 裡的柔和配色。
  4. 跟 Flask 要店家資料（/api/shops，GeoJSON 格式），把視角移到店家範圍，並限制不能拖太遠。
  5. 把店家畫成「圓點圖層」，點圓點跳出小視窗（店名、類別、營業狀態、店家頁連結）。
  6.（第 2 階段）找出每間店在哪棟建築（point-in-polygon），把有店家的建築塗成強調色；
     點建築，下方跳出面板列出裡面的店家。static/campus_buildings.geojson 存在時，裡面的建築優先使用。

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

  // ==================== 第 2 階段：建築互動 ====================
  // 流程：找出每間店落在哪棟建築 → 把「有店家的建築」複製到新圖層、塗強調色 → 點建築打開下方面板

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
  let buildingInfo = new Map();   // 建築 key → { name, shops }，點建築時用來填面板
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

    // 組出新圖層的 GeoJSON（有店家的建築外框複製過來）＋ 面板要用的資料
    const features = [];
    const newInfo = new Map();
    for (const [key, b] of buildings) {
      // 建築名稱：自訂建築用檔案裡的 name；其他用這棟店家的 building 欄，出現最多次的那個
      const name = b.name || mostCommon(b.shops.map(function (s) { return s.building; }));
      newInfo.set(key, { name: name, shops: b.shops });
      features.push({
        type: "Feature",
        geometry: { type: "MultiPolygon", coordinates: b.polygons },   // 外框統一存成 MultiPolygon
        properties: { key: key, height: b.height, base: b.base },
      });
    }

    buildingInfo = newInfo;
    map.getSource("shop-buildings").setData({ type: "FeatureCollection", features: features });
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

  // ---------- 下方面板 ----------
  const panelEl = document.getElementById("building-panel");

  function openPanel(key) {
    const info = buildingInfo.get(key);
    if (!info) return;
    // 排序：營業中的排前面，其他（休息中、未知）依店名排
    // localeCompare(..., "zh-Hant")：用中文的規則比較字串
    const shops = info.shops.slice().sort(function (a, b) {
      if ((a.open === true) !== (b.open === true)) return a.open === true ? -1 : 1;
      return a.name.localeCompare(b.name, "zh-Hant");
    });

    document.getElementById("building-panel-title").textContent = info.name || "這棟建築";
    document.getElementById("building-panel-count").textContent = shops.length + " 間店";
    const list = document.getElementById("building-panel-list");
    list.replaceChildren();   // 清掉上一次的清單
    for (const s of shops) {
      // 跟圓點小視窗一樣用 createElement + textContent，店名不會被當成網頁程式碼
      const li = document.createElement("li");
      const name = document.createElement("strong");
      name.textContent = s.name;
      const dot = document.createElement("span");
      dot.className = "status-dot";
      dot.style.background = s.open === true ? COLORS.shopOpen
                           : s.open === false ? COLORS.shopClosed : COLORS.shopUnknown;
      const meta = document.createElement("div");
      meta.className = "caption";
      meta.append(dot, (s.category ? s.category + "｜" : "") + STATUS_TEXT[s.open]);
      const link = document.createElement("a");
      link.href = "/shop/" + s.id;
      link.textContent = "看店家 →";
      li.append(name, meta, link);
      list.append(li);
    }
    panelEl.hidden = false;
    list.scrollTop = 0;
  }

  function closePanel() { panelEl.hidden = true; }
  document.getElementById("building-panel-close").addEventListener("click", closePanel);

  // 點強調的建築 → 打開面板。但如果點的地方剛好有店家圓點，交給圓點（維持第 1 階段的小視窗）
  map.on("click", "shop-buildings", function (e) {
    if (map.queryRenderedFeatures(e.point, { layers: ["shops"] }).length) return;
    openPanel(e.features[0].properties.key);   // e.features[0] = 點到的最上面那棟
  });
  // 點地圖上空白的地方（不是圓點、也不是有店的建築）→ 關掉面板
  map.on("click", function (e) {
    const hits = map.queryRenderedFeatures(e.point, { layers: ["shops", "shop-buildings"] });
    if (!hits.length) closePanel();
  });
  map.on("mouseenter", "shop-buildings", function () { map.getCanvas().style.cursor = "pointer"; });
  map.on("mouseleave", "shop-buildings", function () { map.getCanvas().style.cursor = ""; });

  // "load" = 底圖樣式下載完成，這時才能改顏色、加圖層
  map.on("load", function () {
    restyleBaseMap();
    // 店家資料和自訂建築兩個都拿到後再開始（自訂建築讀失敗會回傳空陣列，不會讓這裡失敗）
    Promise.all([shopsPromise, loadCustomBuildings()])
      .then(function (results) {
        addShops(results[0]);
        shopFeatures = results[0].features;
        customBuildings = results[1];
        addBuildingLayer();
      })
      .catch(function (err) {
        console.error(err);
        showFallback("暫時讀不到店家資料，請檢查網路連線後重新整理。");
      });
  });
})();
