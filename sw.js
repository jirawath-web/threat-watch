// Service worker ของ ข่าวไอทีประจำวัน
// - ตัวแอป (index.html ฯลฯ): เปิดจากแคชก่อนแล้วอัปเดตเบื้องหลัง (เปิดครั้งถัดไปจะเห็นเวอร์ชันใหม่)
// - news.json / feeds.json: ลองโหลดจากเน็ตก่อน ถ้าออฟไลน์ใช้ชุดล่าสุดที่เคยโหลดไว้
// - รูปข่าว ฟอนต์ และ GitHub API (คนละโดเมน): ไม่ยุ่ง ให้เบราว์เซอร์โหลดตามปกติ
const VERSION = "tw-v7";
const SHELL = ["./", "index.html", "manifest.json", "icons/icon-192.png", "icons/icon-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;

  if (/\/(news|feeds)\.json$/.test(url.pathname)) {
    e.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(VERSION).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req))
    );
    return;
  }

  e.respondWith(
    caches.match(req, { ignoreSearch: true }).then((hit) => {
      const net = fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(VERSION).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => hit || caches.match("index.html"));
      return hit || net;
    })
  );
});
