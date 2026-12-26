/*
  Service worker：讓網站可以「安裝」成 app，並在沒網路時顯示離線頁面。
  它是在手機背景執行的 JavaScript，跟頁面裡的 <script> 不一樣。

  策略（刻意保持簡單）：
  - 頁面（HTML）：一律先連網路拿最新的；連不上才顯示離線頁面。
    → 店家、評論永遠是最新的，不會看到舊資料。
  - 樣式、圖示（/static/）：先用手機裡存好的，背景再更新，打開比較快。

  ⚠️ 改了 style.css 等檔案，手機卻沒更新時：把下面的 VERSION 數字加 1。
*/
const VERSION = "v54";  // v53：群組邀請、投票也發推播，開關改名「推播通知」；v52：推播通知（push、notificationclick 事件，個人資料頁 push.js）；v51：聊天選單分精簡／完整、宿舍與系館選單、揪人、帶連結的訊息；v50：聊天的「??:?? 可以嗎？」改成時間軸自選；v49：合併 main（組員的轉盤修改）和多國語言階段 3～4，比兩邊的 v48 都大，手機才一定會更新；多國語言分支 v48：多國語言階段 4b（report.js 用 t()、離線頁中英並列）；v47：多國語言階段 3d（rooms.js 用 t()）；v46：多國語言階段 3c（chat.js、notifications.js 用 t()）；v45：多國語言階段 3b（auth.js 用 t()）； main v48：轉盤中央改放 logo；v47：轉盤中獎改鮭魚色、拿掉 🎉；v46：距離改用走路 1500 公尺、轉盤改 2.5 次方；v45：沒評論的店不計評價； v44：多國語言階段 2d（評分留言、校園地圖、map3d.js、map.js 用 t()；單複數、同字不同義）；v43：多國語言階段 2c（幫我決定、轉盤、幫我推薦、recommend.js、wheel.js 用 t()）；v42：PWA 圖示改成橘底＋米黃圓角框；v41：多國語言階段 2b（找店家、店家頁、geo.js、info.js、crowd.js 用 t()）；v40：PWA 主畫面圖示換成新 logo；v39：多國語言階段 1（外框、首頁、navigation.js 用 t()）；v38：多國語言階段 0（static/i18n.js、語言切換）；v37：骰子頁整頁被撐寬、導覽列跑掉；v36：介面改版 12 通知；v35：介面改版 10／11／13 群組聊天、群組對話、發起投票；v34：對話框打開時焦點放在標題；v33：介面改版 07～09 聊天、好友私訊、私訊對話；v32：介面改版 06 個人資料；v31：介面改版 05 校園地圖；v30：介面改版 01 首頁；v29：介面改版 04 評分留言；v28：介面改版 03 幫我決定；v27：介面改版 02 找店家；v26：介面改版第 2 步（橘色頁首、底部導覽列、側邊欄）；v25：介面改版第 1 步（顏色、字型、元件）；v19（main）：好友對話框；v20～v21（feature-user-report）：人潮回報按鈕、即時標籤；v22：合併兩邊（比兩邊都大，手機才一定會更新）；v23：/info「人少優先」排序；v24：店家頁熱門時段統計圖
const CACHE = `nthu-eat-${VERSION}`;
const OFFLINE_URL = "/offline";
const PRECACHE = [
  OFFLINE_URL,
  "/static/style.css",
  "/static/icons/icon-192.png",
];

// 安裝：先把離線頁面和樣式存起來
self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)));
  self.skipWaiting();
});

// 啟用：刪掉舊版本的快取
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;               // 送出評論（POST）不經過快取
  const url = new URL(request.url);
  if (url.origin !== location.origin) return;         // 地圖等外部資源交給瀏覽器處理

  // 頁面：先網路，失敗才給離線頁面
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE_URL)));
    return;
  }

  // /static/ 的檔案：先用快取，同時在背景更新
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.open(CACHE).then((cache) =>
        cache.match(request).then((cached) => {
          const network = fetch(request)
            .then((response) => {
              if (response.ok) cache.put(request, response.clone());
              return response;
            })
            .catch(() => cached);
          return cached || network;
        })
      )
    );
  }
});

// ------------------------------------------------------------------
// 推播通知：伺服器（push_service.py）送來推播時，就算 app 關著，手機也會叫醒這個檔案
// ------------------------------------------------------------------
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (error) {
    data = {};   // 內容不是 JSON 也照樣顯示一則通知
  }
  // waitUntil：告訴瀏覽器「等通知顯示完再讓我休息」，不然 service worker 可能先被關掉
  event.waitUntil(
    self.registration.showNotification(data.title || "NTHU EAT", {
      body: data.body || "",
      icon: "/static/icons/icon-192.png",
      tag: data.tag,                      // 同一位好友的通知疊成一則
      renotify: Boolean(data.tag),        // 疊上去時還是要震動提醒
      data: { url: data.url || "/friends?tab=list" },
    })
  );
});

// 點通知：已經有開著的分頁就切過去，沒有就開新的
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  // 只接受站內路徑（/ 開頭、不是 //），避免被導到別的網站
  const path = event.notification.data && event.notification.data.url;
  const safePath = typeof path === "string" && path.startsWith("/") && !path.startsWith("//")
    ? path : "/friends?tab=list";
  const target = new URL(safePath, self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if (new URL(client.url).origin === self.location.origin && "navigate" in client) {
          // navigate 失敗（例如那個分頁不歸這個 service worker 管）就改開新分頁
          return client.focus()
            .then(() => client.navigate(target))
            .catch(() => self.clients.openWindow(target));
        }
      }
      return self.clients.openWindow(target);
    })
  );
});
