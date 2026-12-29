/* Service worker: giữ bản sao của trang và app.js để mở lại được giao diện khi máy chủ chưa chạy hoặc mất kết nối.
   Chỉ chạm vào "/" và "/static/*". Mọi lời gọi API (/chat, /phien, ...) luôn đi thẳng ra máy chủ, không bao giờ được lưu đệm,
   nên không thể trả lời "cũ" thay cho máy chủ. Đổi PHIEN_BAN mỗi khi sửa giao diện để xóa bản đệm cũ. */
const PHIEN_BAN = "v18";
const KHO = "tro-ly-dang-ky-" + PHIEN_BAN;
const VO_GIAO_DIEN = ["/", "/static/app.js", "/static/thanh-ben.js", "/static/dang-ky.js", "/static/phong-chu.css", "/static/logo.png", "/static/fonts/tieu-de-400.woff2",
  ...["vietnamese", "latin"].flatMap((t) => [400, 500, 600, 700].map((w) => `/static/fonts/${t}-${w}.woff2`))];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(KHO).then((c) => c.addAll(VO_GIAO_DIEN)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ds) => Promise.all(ds.filter((k) => k !== KHO).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== self.location.origin) return;
  if (!(u.pathname === "/" || u.pathname.startsWith("/static/"))) return;
  e.respondWith(
    fetch(e.request)                                         // có mạng: lấy bản mới nhất và cập nhật bản đệm
      .then((r) => { if (r.ok) { const b = r.clone(); caches.open(KHO).then((c) => c.put(e.request, b)); } return r; })
      .catch(() => caches.match(e.request, { ignoreSearch: true }))   // mất mạng hoặc máy chủ tắt: dùng bản đệm
  );
});
