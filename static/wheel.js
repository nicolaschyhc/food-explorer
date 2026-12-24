/*
  轉盤（骰子頁的「🎡 轉盤」按鈕）

  流程：
  1. 讀骰子頁表單的條件（類別、預算、開關、推薦模式）
  2. 試著取得使用者位置（失敗也沒關係，只是推薦分數不算距離）。位置只在瀏覽器裡用，不會傳給伺服器
  3. 跟 Flask 的 /api/recommend 要「符合條件的店」和它們不需要位置的分數（評價、預算符合度）
  4. 在瀏覽器裡用 FoodRec（static/recommend.js）加上距離、算推薦分數、取前 8 家、照分數 2.5 次方抽出一家
  5. 用 canvas 畫出轉盤：每格大小 = 這一格的權重占全部的比例（格子越大越容易中，看到的就是真正的機率）
  6. 用 CSS 動畫把轉盤轉幾圈，剛好停在抽中的那一格
  7. 停下後顯示那家店的卡片（大字推薦分數＋量尺），卡片 HTML 跟 /api/recommend/cards 要

  另外：按 Roll（原本的隨機抽）後的結果卡片，如果 5 分鐘內定位過，也會自動補上距離、重算分數。
*/
(function () {
  // 8 格的顏色（夠鮮豔、相鄰的顏色差異大，上面的黑字也看得清楚）
  const COLORS = ["#FF8FB8", "#FFC15E", "#7ED6A0", "#7FB2FF", "#C9A0FF", "#FFE066", "#FF9E7A", "#7AD7D3"];
  // 使用者在系統設定裡開了「減少動態效果」時，轉盤只轉一下下（照顧容易頭暈的人）
  const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const SPIN_MS = REDUCED ? 800 : 4500;   // 轉多久（毫秒）
  const TURNS = REDUCED ? 1 : 6;          // 停下前先轉幾整圈

  let rotation = 0;        // 轉盤目前總共轉了幾度（一直累加，下一次才會接著轉，不會倒轉回去）
  let spinning = false;    // 轉動中不能再按

  // 新觀念：async / await。
  // geo.js 用 .then() 串接 Promise；這裡改用 await，意思是「等這件事做完再往下一行」，
  // 程式可以照順序由上往下寫，比較好讀。只有在 async function 裡面才能用 await。
  function wait(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function showStatus(text) {
    const status = document.getElementById("wheel-status");
    status.textContent = text;
    status.hidden = !text;
  }

  // 把表單內容整理成網址參數（例如 tags=台式&tags=日式&budget=150&mode=hurry&page=dice）
  // 只有篩選條件，沒有位置
  function readForm(form) {
    // FormData：一次把表單裡所有欄位讀出來；URLSearchParams 再把它變成網址參數（同名的類別會全部保留）
    const params = new URLSearchParams(new FormData(form));
    params.delete("roll");                 // 這是 Roll 按鈕的參數，轉盤用不到
    params.set("page", "dice");            // 告訴伺服器用骰子頁的篩選條件
    if (!params.get("mode")) params.set("mode", "balanced");
    return params;
  }

  // 店名太長時截短，避免超出格子
  function shorten(name, max) {
    return name.length > max ? name.slice(0, max - 1) + "…" : name;
  }

  // 在 canvas 上畫轉盤。highlight：停下後要強調的那一格（沒有就是 -1）
  function drawWheel(canvas, slices, highlight) {
    const ctx = canvas.getContext("2d");        // 拿到「畫筆」
    const size = canvas.width;
    const center = size / 2;
    const radius = center - 6;
    const total = slices.reduce(function (sum, s) { return sum + s.weight; }, 0);

    ctx.clearRect(0, 0, size, size);            // 先擦乾淨
    // canvas 的角度：0 是正右方（3 點鐘），順時針增加，單位是「弧度」（一整圈 = 2π）。
    // 我們從正上方（12 點鐘，也就是 -π/2）開始，順時針一格一格畫。
    let start = -Math.PI / 2;
    slices.forEach(function (s, i) {
      const angle = (s.weight / total) * Math.PI * 2;   // 這一格占幾弧度 = 權重比例 × 一整圈
      s.start = start;                                  // 記下這格的起點、終點，等一下要算停在哪
      s.end = start + angle;

      // 畫扇形：從圓心出發 → 沿圓弧畫一段 → 回到圓心
      ctx.beginPath();
      ctx.moveTo(center, center);
      ctx.arc(center, center, radius, start, start + angle);
      ctx.closePath();
      ctx.fillStyle = COLORS[i % COLORS.length];
      ctx.globalAlpha = highlight >= 0 && i !== highlight ? 0.35 : 1;   // 停下後，其他格變淡
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.lineWidth = 4;
      ctx.strokeStyle = "#fff";             // 每格之間的白色分隔線
      ctx.stroke();

      // 寫字：把畫布「轉」到這格的中線，沿著半徑方向從外往內寫
      ctx.save();                                // 先記住目前畫布的狀態，寫完再還原
      ctx.translate(center, center);             // 原點移到圓心
      ctx.rotate(start + angle / 2);             // 轉到這一格的中線
      ctx.textAlign = "right";                   // 文字的右端對齊在靠外圈的位置
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#222";
      if (angle > 0.35) {                        // 格子夠大：店名＋分數兩行
        ctx.font = "bold 30px system-ui, sans-serif";
        ctx.fillText(shorten(s.name, 6), radius - 22, -14);
        ctx.font = "24px system-ui, sans-serif";
        ctx.fillText(t("{n} 分", { n: s.score }), radius - 22, 18);   // t()：static/i18n.js 的翻譯函式
      } else if (angle > 0.16) {                 // 格子小：只寫店名
        ctx.font = "bold 24px system-ui, sans-serif";
        ctx.fillText(shorten(s.name, 5), radius - 22, 0);
      }                                          // 格子太小：不寫，看下面的圖例
      ctx.restore();

      start += angle;
    });

    // 抽中的格子最後才描桃紅色粗框：如果跟著上面一起畫，後面畫的隔壁格會蓋掉半邊框線
    if (highlight >= 0) {
      const s = slices[highlight];
      ctx.beginPath();
      ctx.moveTo(center, center);
      ctx.arc(center, center, radius - 4, s.start, s.end);
      ctx.closePath();
      ctx.lineWidth = 9;
      ctx.lineJoin = "round";
      ctx.strokeStyle = "#E4007F";
      ctx.stroke();
    }
  }

  // 圖例：顏色、店名、推薦分數（12/03：不顯示權重和機率，那些只在後台計算用）
  function drawLegend(list, slices, highlight) {
    list.innerHTML = "";
    slices.forEach(function (s, i) {
      const li = document.createElement("li");
      if (i === highlight) li.className = "win";
      const dot = document.createElement("span");
      dot.className = "dot";
      dot.style.background = COLORS[i % COLORS.length];
      const name = document.createElement("span");
      // textContent（不是 innerHTML）：店名只會被當成文字，不會被當成 HTML 執行
      name.textContent = (i === highlight ? "🎉 " : "") + s.name + "　" + t("{n} 分", { n: s.score });
      li.append(dot, name);
      list.appendChild(li);
    });
  }

  // 算出要轉到幾度，才會讓「抽中的那一格」停在正上方的指針下面
  function spinTo(canvas, slice) {
    // 這格中線的角度，換成「從正上方順時針算幾度」
    const centerDeg = ((slice.start + slice.end) / 2 + Math.PI / 2) * 180 / Math.PI;
    const widthDeg = (slice.end - slice.start) * 180 / Math.PI;
    // 不要每次都停在正中間：在格子寬度的 ±35% 內隨便偏一點，看起來比較自然（還是在同一格裡）
    const jitter = (Math.random() - 0.5) * widthDeg * 0.7;
    // 轉盤順時針轉 R 度後，原本在 a 度的點會跑到 a + R 度。要停在指針（0 度）→ R = −a（再加幾整圈）
    const target = -(centerDeg + jitter);
    // % 360：只看「還差幾度」（0～360），再加上 TURNS 整圈，保證一定是往前轉
    const extra = (((target - rotation) % 360) + 360) % 360;
    rotation += TURNS * 360 + extra;
    // cubic-bezier：速度曲線。一開始很快、最後慢慢停下來，像真的轉盤
    canvas.style.transition = "transform " + SPIN_MS + "ms cubic-bezier(0.15, 0.85, 0.2, 1)";
    canvas.style.transform = "rotate(" + rotation + "deg)";
  }

  async function spin() {
    if (spinning) return;
    spinning = true;
    const form = document.getElementById("dice-form");
    const btn = document.getElementById("wheel-btn");
    const area = document.getElementById("wheel-area");
    const canvas = document.getElementById("wheel-canvas");
    const legend = document.getElementById("wheel-legend");
    const result = document.getElementById("dice-result");
    btn.disabled = true;

    try {
      // ---- 1. 位置（拿不到就算了，推薦分數不算距離） ----
      showStatus(t("正在取得你的位置…"));
      const position = await window.FoodRec.positionForButton();

      // ---- 2. 跟 Flask 要符合條件的店（只送篩選條件，不送位置） ----
      showStatus(t("正在挑選推薦分數最高的店…"));
      const params = readForm(form);
      let data, maxDist = null;
      try {
        data = await window.FoodRec.getJSON(btn.dataset.url + "?" + params);
        if (position) maxDist = await window.FoodRec.maxDistance();
      } catch (error) {
        showStatus(t("轉盤發生問題，請檢查網路連線後再試一次。"));
        return;
      }
      if (!data.candidates.length) {
        area.hidden = true;
        result.innerHTML = "";
        showStatus(t("沒有符合條件的店，放寬一點條件試試看"));
        return;
      }

      // ---- 3. 在瀏覽器裡排名、取前 8 家、照分數 2.5 次方抽一家 ----
      const top = window.FoodRec.rank(data.candidates, data.weights, position, maxDist)
        .slice(0, window.FoodRec.WHEEL_SIZE);
      const weights = window.FoodRec.wheelWeights(top);
      const winnerIndex = window.FoodRec.pickWeighted(weights);
      const slices = top.map(function (c, i) {
        return { name: c.name, score: Math.round(c.total), weight: weights[i] };
      });
      // 轉盤轉的同時，先去要抽中那家的卡片（轉完就能馬上顯示）
      params.set("ids", String(top[winnerIndex].id));
      const cardPromise = window.FoodRec.getJSON(btn.dataset.cardsUrl + "?" + params);

      // ---- 4. 畫轉盤、開始轉 ----
      result.innerHTML = "";               // 清掉上一次（或 Roll）的結果
      area.hidden = false;
      drawWheel(canvas, slices, -1);
      drawLegend(legend, slices, -1);
      area.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "start" });
      showStatus(t("轉盤上有 {n} 家推薦的店，轉轉看…", { n: slices.length }) +
                 (position ? "" : " " + t("沒有取得你的位置，這次推薦分數不含距離（只看評價和預算）。")));
      await wait(60);                      // 等瀏覽器把轉盤畫到畫面上，動畫才會從現在的角度開始
      spinTo(canvas, slices[winnerIndex]);
      await wait(SPIN_MS + 100);           // 等動畫跑完

      // ---- 5. 停下：強調抽中的格子，顯示店家卡片 ----
      drawWheel(canvas, slices, winnerIndex);
      drawLegend(legend, slices, winnerIndex);
      const winner = slices[winnerIndex];
      showStatus("🎉 " + t("轉到了：{name}（推薦分數 {score}）", { name: winner.name, score: winner.score }));
      if (navigator.vibrate) navigator.vibrate(60);   // 支援的手機會輕輕震一下
      try {
        const card = await cardPromise;
        result.innerHTML = card.html;
        window.FoodRec.enhance(result, position, maxDist);   // 補上距離（跟轉盤上的分數同一個算法）
        try { if (window.FoodMap) window.FoodMap.initMaps(); } catch (e) {}   // 地圖畫不出來也不影響結果
        result.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "nearest" });
      } catch (error) {
        result.innerHTML = "";
        showStatus("🎉 " + t("轉到了：{name}（店家卡片暫時載入失敗，可以到店家資訊頁搜尋）", { name: winner.name }));
      }
    } finally {
      // finally：不管上面成功、失敗還是中途 return，最後都會執行 → 按鈕一定會恢復可以按
      spinning = false;
      btn.disabled = false;
    }
  }

  // Roll（原本的隨機抽）的結果卡片：伺服器畫的是不含距離的分數。
  // 進頁面時用 getKnownPosition()（不會跳出詢問視窗）：5 分鐘內定位過、或之前允許過定位，就補上距離。
  function enhanceRollResult() {
    const result = document.getElementById("dice-result");
    if (!result || !result.querySelector(".rec")) return;
    window.FoodGeo.getKnownPosition().then(function (pos) {
      if (!pos) return;
      window.FoodRec.maxDistance().then(function (maxDist) { window.FoodRec.enhance(result, pos, maxDist); });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    const btn = document.getElementById("wheel-btn");
    if (!btn || !window.FoodGeo || !window.FoodRec) return;   // geo.js 或 recommend.js 沒載到就不用做
    btn.addEventListener("click", spin);
    enhanceRollResult();
  });
})();
