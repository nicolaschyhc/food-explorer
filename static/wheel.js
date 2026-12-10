/*
  加權轉盤（骰子頁的「🎡 加權轉盤」按鈕）

  流程：
  1. 讀骰子頁表單的條件（類別、預算、開關、推薦模式）
  2. 試著取得使用者位置（失敗也沒關係，只是推薦分數不算距離）
  3. POST 給 Flask 的 /dice/wheel → 拿回 8 家店（含推薦分數）和「抽中第幾格」
  4. 用 canvas 畫出轉盤：每格大小 = 推薦分數占全部的比例
  5. 用 CSS 動畫把轉盤轉幾圈，剛好停在抽中的那一格
  6. 停下後顯示那家店的卡片（大字推薦分數＋量尺）

  為什麼由伺服器決定結果，而不是在瀏覽器抽？
  抽籤規則（照推薦分數的平方加權）放在 Python（recommend.pick_wheel），可以寫測試確認機率正確；
  瀏覽器只負責「演出」，把轉盤轉到指定的格子。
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

  // 把表單內容整理成要送給 Flask 的資料
  function readForm(form) {
    // FormData：一次把表單裡所有欄位讀出來。getAll 拿同名的全部值（類別可以複選）
    const data = new FormData(form);
    return {
      tags: data.getAll("tags"),
      budget: Number(data.get("budget")),
      only_open: data.get("only_open") === "1",            // 沒打勾的 checkbox 拿到的是 null
      include_unknown: data.get("include_unknown") === "1",
      mode: data.get("mode") || "balanced",
    };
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
        ctx.fillText(s.score + " 分", radius - 22, 18);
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
      name.textContent = (i === highlight ? "🎉 " : "") + s.name + "　" + s.score + " 分";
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
      // ---- 1. 位置（拿不到就算了） ----
      showStatus("正在取得你的位置…");
      let position = null;
      try {
        position = await window.FoodGeo.getPosition();
        if (window.FoodMap) window.FoodMap.setUserPosition(position.lat, position.lon);
      } catch (reason) {
        position = null;   // 拒絕定位、逾時、http 網站…都一樣：推薦分數不算距離
      }

      // ---- 2. 跟 Flask 要轉盤資料 ----
      showStatus("正在挑選推薦分數最高的店…");
      // Object.assign：把位置 {lat, lon} 合併進表單資料裡（沒有位置就只有表單資料）
      const body = Object.assign(readForm(form), position || {});
      let data;
      try {
        const response = await fetch(btn.dataset.url, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!response.ok) throw new Error("server");
        data = await response.json();
      } catch (error) {
        showStatus("轉盤發生問題，請檢查網路連線後再試一次。");
        return;
      }
      if (data.empty) {
        area.hidden = true;
        result.innerHTML = "";
        showStatus(data.note);
        return;
      }

      // ---- 3. 畫轉盤、開始轉 ----
      result.innerHTML = "";               // 清掉上一次（或 Roll）的結果
      area.hidden = false;
      drawWheel(canvas, data.slices, -1);
      drawLegend(legend, data.slices, -1);
      area.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "start" });
      showStatus("轉盤上有 " + data.slices.length + " 家推薦的店，轉轉看…" +
                 (data.note ? " " + data.note : ""));
      await wait(60);                      // 等瀏覽器把轉盤畫到畫面上，動畫才會從現在的角度開始
      spinTo(canvas, data.slices[data.winner]);
      await wait(SPIN_MS + 100);           // 等動畫跑完

      // ---- 4. 停下：強調抽中的格子，顯示店家卡片 ----
      drawWheel(canvas, data.slices, data.winner);
      drawLegend(legend, data.slices, data.winner);
      const winner = data.slices[data.winner];
      showStatus("🎉 轉到了：" + winner.name + "（推薦分數 " + winner.score + "）");
      if (navigator.vibrate) navigator.vibrate(60);   // 支援的手機會輕輕震一下
      result.innerHTML = data.html;
      try { if (window.FoodMap) window.FoodMap.initMaps(); } catch (e) {}   // 地圖畫不出來也不影響結果
      result.scrollIntoView({ behavior: REDUCED ? "auto" : "smooth", block: "nearest" });
    } finally {
      // finally：不管上面成功、失敗還是中途 return，最後都會執行 → 按鈕一定會恢復可以按
      spinning = false;
      btn.disabled = false;
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    const btn = document.getElementById("wheel-btn");
    if (btn) btn.addEventListener("click", spin);
  });
})();
