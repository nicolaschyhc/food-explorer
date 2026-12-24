/*
  店家資訊頁（/info）的「定位」按鈕和「排序」選單。只有 templates/info.html 會載入這支。

  做法：全部在瀏覽器裡完成，位置不會傳給伺服器。
  1. 每張店家卡片（templates/_shop_cards.html）帶著 data-lat、data-lng（座標）和 data-index（原本的順序）。
  2. 知道位置後，用 geo.js 的 FoodGeo.distanceM 算每張卡片的距離，填進卡片的距離欄位。
  3. 選「離我最近」→ 依距離重新排列卡片；選「預設排序」→ 照 data-index 排回原本的順序。
     沒有座標的店：不顯示距離，排在最後。
  4. 選「人少優先」→ 依卡片的 data-crowd（伺服器放的即時人潮）排：人少 → 普通 → 人多 → 尚無即時回報。
     同一級裡照 data-index（原本的順序）。這個排序不需要位置，也不會向瀏覽器要位置。
     只排「頁面上已經有的卡片」（最多 MAX_CARDS 張），所以會顯示一行小字提醒。

  跟篩選（標籤、預算、只看營業中）怎麼一起用？
  篩選是伺服器先挑好店家、送出這一頁；這裡只是把「已經在頁面上的卡片」換個順序，所以兩個自然同時有效。
  換篩選條件時頁面會重新載入，排序的選擇記在 sessionStorage，載入後自動再排一次。
*/
(function () {
  const SORT_KEY = "infoSort";   // sessionStorage 裡記排序選擇的名字（"near"、"crowd" 或沒有）
  const SAVED_SORTS = ["near", "crowd"];   // 這兩種選擇要記住；「預設排序」不用記
  // 人潮的排序順位：數字越小越前面。不在表裡的（none = 尚無即時回報）一律排最後
  const CROWD_ORDER = { low: 0, normal: 1, high: 2 };
  const CROWD_LAST = 3;

  document.addEventListener("DOMContentLoaded", function () {
    const list = document.getElementById("shop-list");
    const bar = document.getElementById("geo-bar");
    if (!list || !bar || !window.FoodGeo) return;   // 沒有搜尋結果（或 geo.js 沒載到）就不用做

    const select = document.getElementById("sort-select");
    const locateBtn = document.getElementById("locate-btn");
    const status = document.getElementById("geo-status");
    const sortNote = document.getElementById("sort-note");
    const cards = Array.from(list.querySelectorAll(".card"));
    let userPos = null;   // 使用者位置 { lat, lon }；還不知道就是 null

    bar.hidden = false;   // JS 有在動才顯示按鈕（沒有 JS 時按了也沒用，乾脆不顯示）

    function showStatus(text) {
      status.textContent = text;
      status.hidden = !text;
    }

    // 這張卡片離使用者幾公尺；店家沒有座標就回傳 null
    function cardDistance(card) {
      const lat = parseFloat(card.dataset.lat);
      const lng = parseFloat(card.dataset.lng);
      if (!userPos || !Number.isFinite(lat) || !Number.isFinite(lng)) return null;
      return window.FoodGeo.distanceM(userPos.lat, userPos.lon, lat, lng);
    }

    // 把距離文字填進每張卡片（沒有座標的店維持隱藏）
    function showDistances() {
      cards.forEach(function (card) {
        const box = card.querySelector(".distance");
        const meters = cardDistance(card);
        box.textContent = meters === null ? "" : "📍 " + window.FoodGeo.distanceText(meters);
        box.hidden = meters === null;
      });
    }

    // 這張卡片的人潮順位（0 人少、1 普通、2 人多、3 尚無即時回報）
    function crowdRank(card) {
      const rank = CROWD_ORDER[card.dataset.crowd];
      return rank === undefined ? CROWD_LAST : rank;
    }

    // 「依目前顯示的店家排序」小字：只有選「人少優先」時顯示
    function showSortNote() {
      if (sortNote) sortNote.hidden = select.value !== "crowd";
    }

    // 依目前的選擇排列卡片
    function applySort() {
      const byDistance = select.value === "near" && userPos;
      const byCrowd = select.value === "crowd";
      const sorted = cards.slice().sort(function (a, b) {
        const ia = Number(a.dataset.index), ib = Number(b.dataset.index);
        if (byCrowd) return crowdRank(a) - crowdRank(b) || ia - ib;   // 人少優先；同一級照原本的順序
        if (!byDistance) return ia - ib;                 // 預設排序：照原本的順序
        const da = cardDistance(a), db = cardDistance(b);
        if (da === null && db === null) return ia - ib;  // 兩間都沒座標：照原本的順序
        if (da === null) return 1;                       // 沒座標的排後面
        if (db === null) return -1;
        return da - db || ia - ib;                       // 由近到遠；一樣遠就照原本的順序
      });
      // append 一個「已經在頁面上」的元素，會把它搬到最後面，不會複製。
      // 依序全部 append 一次，就排好了。卡片裡的小地圖跟著搬，不用重畫。
      sorted.forEach(function (card) { list.append(card); });
    }

    // 記住／忘記排序的選擇（換篩選、換頁回來時還在）
    function rememberSort() {
      try {
        if (SAVED_SORTS.includes(select.value)) sessionStorage.setItem(SORT_KEY, select.value);
        else sessionStorage.removeItem(SORT_KEY);
      } catch (e) {}
    }

    // 拿到位置之後：顯示距離、照目前的選擇排序
    function usePosition(pos) {
      userPos = pos;
      showDistances();
      applySort();
      showStatus(select.value === "near"
        ? t("已依距離排序（直線距離，步行時間已加上繞路估計）。沒有座標的店排在最後。")
        : t("已顯示每間店的距離，排序可以選「離我最近」。"));   // t()：static/i18n.js 的翻譯函式
    }

    // 按「定位」或選「離我最近」但還不知道位置時：向瀏覽器要位置
    function locate() {
      locateBtn.disabled = true;
      showStatus(t("正在取得你的位置…"));
      window.FoodGeo.getPosition()
        .then(usePosition)
        .catch(function (reason) {
          // 失敗：退回預設排序，頁面其他功能照常
          select.value = "default";
          rememberSort();
          showSortNote();
          applySort();
          showStatus(window.FoodGeo.ERROR_TEXT[reason] || t("暫時抓不到你的位置，已維持原本排序。"));
        })
        .finally(function () { locateBtn.disabled = false; });
    }

    locateBtn.addEventListener("click", locate);

    select.addEventListener("change", function () {
      rememberSort();
      showSortNote();
      if (select.value === "near" && !userPos) {
        locate();   // 還不知道位置 → 先定位，拿到後自動排序
      } else if (userPos) {
        usePosition(userPos);   // 已經知道位置 → 直接換排序
      } else {
        applySort();
        showStatus("");
      }
    });

    // 進頁面時：上次選過「離我最近」或「人少優先」就先選好
    try {
      const saved = sessionStorage.getItem(SORT_KEY);
      if (SAVED_SORTS.includes(saved)) select.value = saved;
    } catch (e) {}
    showSortNote();
    applySort();   // 「人少優先」不用等位置，馬上排；其他選擇在這裡等於照原本順序，不會變

    // 5 分鐘內在別頁定位過、或之前允許過定位 → 不用再按，自動顯示距離
    window.FoodGeo.getKnownPosition().then(function (pos) {
      if (pos) usePosition(pos);
      else if (select.value === "near") locate();   // 上次選了「離我最近」但位置過期了 → 再抓一次
    });
  });
})();
