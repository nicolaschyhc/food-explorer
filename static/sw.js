/*
  Service worker：讓網站可以「安裝」成 app，並在沒網路時顯示離線頁面。
  它是在手機背景執行的 JavaScript，跟頁面裡的 <script> 不一樣。

  策略（刻意保持簡單）：
  - 頁面（HTML）：一律先連網路拿最新的；連不上才顯示離線頁面。
    → 店家、評論永遠是最新的，不會看到舊資料。
  - 樣式、圖示（/static/）：先用手機裡存好的，背景再更新，打開比較快。

  ⚠️ 改了 style.css 等檔案，手機卻沒更新時：把下面的 VERSION 數字加 1。
*/
const VERSION = "v21";  // v18：合併 main（「加權轉盤」改名「轉盤」）與房間投票頁面、通知；v19：合併使用者回報（v9）；v20：人潮回報按鈕（crowd.js）；v21：即時人潮標籤樣式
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
