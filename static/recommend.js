/*
  加權推薦：瀏覽器這邊的計算（window.FoodRec）＋ 店家資訊頁的「✨ 幫我推薦」按鈕。
  店家資訊頁（info.html）和骰子頁（dice.html）都會載入這支；骰子頁的轉盤在 static/wheel.js。

  為什麼距離要在瀏覽器算？
  照 CLAUDE.md 的規則，使用者位置只能留在瀏覽器（不能放進網址、不能傳給伺服器）。
  所以分工是：
    伺服器（recommend.py）：評價符合度、預算符合度、模式權重 → /api/recommend 傳過來
    瀏覽器（這裡）        ：距離符合度（用 geo.js 的 FoodGeo）、加總、排名、轉盤的抽籤權重

  推薦分數 = 100 ×（距離權重 × 距離符合度 + 評價權重 × 評價符合度 + 預算權重 × 預算符合度）
  - 距離符合度 = 1 − 距離 ÷ 最遠距離（最小 0）。最遠距離 = 全部店家裡相距最遠的兩家（/api/shops 的座標）
  - 有位置、但店家沒座標 → 距離符合度給 0.5
  - 沒有位置 → 不計距離，評價和預算的權重按比例放大（跟 recommend.py 的 score_without_distance 一樣）
  - 店家沒有評論（rating 是 null）→ 不計評價，距離和預算的權重按比例放大（同一個做法）
*/
(function () {
  // ============ 可以調整的數字 ============
  const UNKNOWN_SCORE = 0.5;        // 店家沒有座標時的距離符合度（跟 recommend.py 的 UNKNOWN_SCORE 一樣）
  const FALLBACK_MAX_M = 1000;      // 有座標的地點不到兩個時，最遠距離先用 1000 公尺
  const WHEEL_SIZE = 8;             // 轉盤上放幾家店
  const MIN_WHEEL_WEIGHT = 1;       // 推薦分 0 的店在轉盤上也留一點點位置
  // =======================================

  // ---------- 最遠距離：全部店家裡，相距最遠的兩家店 ----------
  // 店家座標跟 3D 地圖共用 /api/shops（GeoJSON），只抓一次，算好就記住（maxPromise）
  let maxPromise = null;
  function maxDistance() {
    if (!maxPromise) {
      maxPromise = fetch("/api/shops")
        .then(function (res) { if (!res.ok) throw new Error("server"); return res.json(); })
        .then(function (geojson) {
          // 同一棟樓的店座標一樣，先去掉重複的座標，要算的組合會少很多
          const seen = new Set();
          const points = [];
          geojson.features.forEach(function (f) {
            const [lng, lat] = f.geometry.coordinates;   // GeoJSON 的順序是 [經度, 緯度]
            const key = lat + "," + lng;
            if (!seen.has(key)) { seen.add(key); points.push([lat, lng]); }
          });
          // 兩兩一組都算一次距離，留最大的
          let farthest = 0;
          for (let i = 0; i < points.length; i++) {
            for (let j = i + 1; j < points.length; j++) {
              const d = window.FoodGeo.distanceM(points[i][0], points[i][1], points[j][0], points[j][1]);
              if (d > farthest) farthest = d;
            }
          }
          return farthest > 0 ? farthest : FALLBACK_MAX_M;
        })
        .catch(function () { maxPromise = null; return FALLBACK_MAX_M; });   // 失敗下次再試，這次先用預設值
    }
    return maxPromise;
  }

  // ---------- 一家店的推薦分數 ----------
  // c：{ lat, lng, rating, budget }（rating、budget 是伺服器算好的 0～1 分數；沒有評論的店 rating 是 null）
  // w：{ distance, rating, budget } 三個權重；pos：使用者位置 { lat, lon } 或 null
  // 回傳 { total: 0～100（小數 1 位）, distanceScore: 0～1 或 null, meters: 公尺或 null }
  function score(c, w, pos, maxDist) {
    let distanceScore = null, meters = null;
    if (pos) {
      if (Number.isFinite(c.lat) && Number.isFinite(c.lng)) {
        meters = window.FoodGeo.distanceM(pos.lat, pos.lon, c.lat, c.lng);
        distanceScore = Math.max(0, 1 - meters / maxDist);   // 比最遠還遠 → 0，不會變負的
      } else {
        distanceScore = UNKNOWN_SCORE;
      }
    }
    // [權重, 分數] 的清單；沒有位置就不放距離、沒有評論就不放評價，權重除以「用到的權重總和」，加起來還是 1
    const parts = [[w.budget, c.budget]];
    if (Number.isFinite(c.rating)) parts.push([w.rating, c.rating]);   // null（沒評論）不是有限的數字
    if (distanceScore !== null) parts.push([w.distance, distanceScore]);
    const weightSum = parts.reduce(function (s, p) { return s + p[0]; }, 0);
    const sum = parts.reduce(function (s, p) { return s + p[0] * p[1]; }, 0);
    return { total: Math.round(sum / weightSum * 1000) / 10, distanceScore: distanceScore, meters: meters };
  }

  // 全部算分數，由高到低排好（分數一樣時維持伺服器給的順序）
  function rank(cands, w, pos, maxDist) {
    return cands
      .map(function (c, i) { return Object.assign({ index: i }, c, score(c, w, pos, maxDist)); })
      .sort(function (a, b) { return b.total - a.total || a.index - b.index; });
  }

  // 轉盤每一格的權重 = 推薦分數的平方（分數最少當作 MIN_WHEEL_WEIGHT）
  // 平方會放大差距：90 分 vs 60 分，原本 1.5 倍，平方後 2.25 倍，高分的店更容易中
  function wheelWeights(list) {
    return list.map(function (c) { return Math.max(c.total, MIN_WHEEL_WEIGHT) ** 2; });
  }

  // 照權重隨機抽一格，回傳第幾格。例如權重 [3, 1]：抽到第 0 格的機率是 3/4
  // 做法：在 0～總和 之間隨機挑一個數，看它落在哪一格的範圍裡
  function pickWeighted(weights, random) {
    const total = weights.reduce(function (s, x) { return s + x; }, 0);
    let r = (random || Math.random)() * total;
    for (let i = 0; i < weights.length; i++) {
      r -= weights[i];
      if (r < 0) return i;
    }
    return weights.length - 1;
  }

  // ---------- 把伺服器畫好的分數區塊，換成「含距離」的版本 ----------
  // 伺服器不知道位置，畫出來的是不含距離的分數；知道位置後，在這裡用 data-* 重算
  function enhance(root, pos, maxDist) {
    if (!pos || !root) return;
    root.querySelectorAll(".rec").forEach(function (box) {
      const d = box.dataset;
      // 沒有評論的店沒有 data-rating，parseFloat 會得到 NaN，score() 就不計評價
      const c = { lat: parseFloat(d.lat), lng: parseFloat(d.lng),
                  rating: parseFloat(d.rating), budget: parseFloat(d.budget) };
      const w = { distance: parseFloat(d.wd), rating: parseFloat(d.wr), budget: parseFloat(d.wb) };
      const result = score(c, w, pos, maxDist);
      box.querySelector(".rec-num").textContent = Math.round(result.total);

      const gauge = box.querySelector(".gauge-distance");
      const percent = Math.round(result.distanceScore * 100);
      gauge.classList.remove("off");
      gauge.querySelector(".gauge-text").textContent =
        result.meters === null ? "這家店還沒有座標" : window.FoodGeo.distanceText(result.meters);
      gauge.querySelector(".gauge-fill").style.width = percent + "%";
      gauge.querySelector(".gauge-track").setAttribute("aria-valuenow", percent);
    });
    // 骰子結果卡片上「沒有取得位置」的提示，有位置了就拿掉
    root.querySelectorAll(".rec-note").forEach(function (note) { note.remove(); });
  }

  // 使用者按按鈕時用：5 分鐘內在別頁定位過就直接用，沒有才向瀏覽器要（可能跳出詢問視窗）
  // 一定成功：拿不到位置就回傳 null（推薦照樣可以用，只是不算距離）
  function positionForButton() {
    const saved = window.FoodGeo.getSavedPosition();
    if (saved) return Promise.resolve(saved);
    return window.FoodGeo.getPosition().catch(function () { return null; });
  }

  // 跟伺服器要 JSON；失敗就丟出錯誤，讓呼叫的人顯示提示
  function getJSON(url) {
    return fetch(url).then(function (res) {
      if (!res.ok) throw new Error("server");
      return res.json();
    });
  }

  window.FoodRec = {
    WHEEL_SIZE: WHEEL_SIZE,
    maxDistance: maxDistance, score: score, rank: rank,
    wheelWeights: wheelWeights, pickWeighted: pickWeighted,
    enhance: enhance, positionForButton: positionForButton, getJSON: getJSON,
  };

  // ==================== 店家資訊頁的「✨ 幫我推薦」 ====================
  function showStatus(text) {
    const status = document.getElementById("rec-status");
    status.textContent = text;
    status.hidden = !text;
  }

  // 推薦結果出現時，先把原本的清單（和 info.js 的排序列）藏起來；取消推薦時照原樣還原
  const OTHER_IDS = ["shop-list", "geo-bar", "geo-status"];
  function hideOthers() {
    OTHER_IDS.forEach(function (id) {
      const el = document.getElementById(id);
      if (!el || el.dataset.recHidden !== undefined) return;
      el.dataset.recHidden = el.hidden ? "1" : "0";   // 記住原本有沒有藏起來
      el.hidden = true;
    });
  }
  function restoreOthers() {
    OTHER_IDS.forEach(function (id) {
      const el = document.getElementById(id);
      if (!el || el.dataset.recHidden === undefined) return;
      el.hidden = el.dataset.recHidden === "1";
      delete el.dataset.recHidden;
    });
  }

  async function recommendShops() {
    const btn = document.getElementById("rec-btn");
    const panel = document.getElementById("rec-panel");
    const list = document.getElementById("rec-list");
    const cancel = document.getElementById("rec-cancel");
    const checked = panel.querySelector('input[name="mode"]:checked');
    const mode = checked ? checked.value : "balanced";
    const modeName = checked ? checked.parentElement.querySelector(".mode-name").textContent : "平衡";
    btn.disabled = true;

    try {
      showStatus("正在取得你的位置…");
      const pos = await positionForButton();

      showStatus("正在計算推薦分數…");
      // location.search：網址上目前的篩選條件（關鍵字、類別、預算…），只從這些店裡推薦
      const params = new URLSearchParams(window.location.search);
      params.set("page", "info");
      params.set("mode", mode);
      let data, cards;
      try {
        data = await getJSON(btn.dataset.url + "?" + params);
        if (!data.candidates.length) {
          showStatus("沒有符合篩選條件的店，放寬一點條件再試試看。");
          return;
        }
        const maxDist = pos ? await maxDistance() : null;
        const top = rank(data.candidates, data.weights, pos, maxDist).slice(0, Number(btn.dataset.max) || 20);
        params.set("ids", top.map(function (c) { return c.id; }).join(","));
        cards = await getJSON(btn.dataset.cardsUrl + "?" + params);
        list.innerHTML = cards.html;
        enhance(list, pos, maxDist);   // 補上距離、換成含距離的分數（跟排名用的是同一個算法）
      } catch (error) {
        showStatus("推薦失敗，請檢查網路連線後再試一次。");
        return;
      }

      hideOthers();
      list.hidden = false;
      cancel.hidden = false;
      try { if (window.FoodMap) window.FoodMap.initMaps(); } catch (e) {}   // 新卡片的小地圖
      showStatus("已用「" + modeName + "」模式排序，分數越高越推薦。" +
                 (pos ? "" : " 沒有取得你的位置，這次推薦分數不含距離（只看評價和預算）。"));
      list.scrollIntoView({ behavior: "smooth", block: "start" });
    } finally {
      btn.disabled = false;
    }
  }

  function cancelRecommend() {
    const list = document.getElementById("rec-list");
    list.innerHTML = "";
    list.hidden = true;
    document.getElementById("rec-cancel").hidden = true;
    restoreOthers();
    showStatus("");
  }

  document.addEventListener("DOMContentLoaded", function () {
    const btn = document.getElementById("rec-btn");
    if (!btn || !window.FoodGeo) return;   // 不是店家資訊頁（或 geo.js 沒載到）就不用做
    btn.addEventListener("click", recommendShops);
    document.getElementById("rec-cancel").addEventListener("click", cancelRecommend);
  });
})();
