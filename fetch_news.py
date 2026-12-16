"""ดึงข่าวจาก feeds.json -> เขียน news.json และส่ง Telegram เมื่อพบคำสำคัญ"""
import calendar
import json
import os
import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urljoin

import feedparser
import requests

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
NEWS_FILE, SEEN_FILE = "news.json", "seen.json"
MAX_ITEMS = 300
PER_SOURCE = 30  # เก็บต่อแหล่งไม่เกินนี้ กันฟีดที่โพสต์ถี่ดันแหล่งอื่นหลุดจากรายการ


def read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def severity(text):
    t = text.lower()
    if re.search(r"zero-day|actively exploited|critical", t):
        return "critical"
    if re.search(r"ransomware|breach|exploit|vulnerab", t):
        return "high"
    return "info"


def iso(entry):
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    ts = calendar.timegm(st) if st else datetime.now(timezone.utc).timestamp()
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def clean(html):
    """ตัดแท็ก HTML, แปลง entity (เช่น &#8230;) และตัดท้ายข้อความที่เว็บ WordPress แปะมา ("The post ... appeared first on ...")"""
    text = unescape(re.sub(r"<[^>]+>", " ", html or ""))
    text = re.sub(r"\s*The post .*? appeared first on .*$", "", text, flags=re.S)
    return re.sub(r"\s+", " ", text).strip()[:220]


def image(entry):
    """หารูปประกอบข่าวจากฟีด (เก็บเฉพาะลิงก์ https ไม่ดาวน์โหลดรูปมาเก็บ)"""
    urls = []
    for key in ("media_thumbnail", "media_content"):
        urls += [m.get("url", "") for m in entry.get(key, []) or []]
    urls += [
        enc.get("href", "")
        for enc in entry.get("enclosures", []) or []
        if enc.get("type", "").startswith("image")
    ]
    html = [entry.get("summary", "")] + [c.get("value", "") for c in entry.get("content", []) or []]
    for h in html:
        m = re.search(r"<img[^>]+src=[\"']([^\"']+)", h or "")
        if m:
            urls.append(m.group(1))
    return next((u for u in urls if u.startswith("https://")), "")


UA = "Mozilla/5.0 (compatible; ThreatWatchBot/1.0)"
MAX_PAGE_FETCH = 25  # จำนวนหน้าบทความสูงสุดที่เปิดหารูปต่อรอบ (ไม่ให้ยิงเว็บต้นทางถี่เกินไป)
META_IMG = re.compile(
    r"<meta[^>]+(?:property|name)=[\"'](?:og:image(?::secure_url)?|twitter:image)[\"'][^>]*>", re.I
)
CONTENT = re.compile(r"content=[\"']([^\"']+)[\"']", re.I)


def og_image(html, base):
    for tag in META_IMG.findall(html):
        m = CONTENT.search(tag)
        if m:
            url = urljoin(base, unescape(m.group(1)))
            if url.startswith("https://"):
                return url
    return ""


def page_image(url):
    """เปิดหน้าบทความ (อ่านไม่เกิน 300 KB) แล้วหา og:image / twitter:image"""
    try:
        with requests.get(url, headers={"User-Agent": UA}, timeout=10, stream=True) as r:
            if r.status_code != 200:
                return ""
            html = r.raw.read(300_000, decode_content=True).decode("utf-8", "ignore")
    except requests.RequestException:
        return ""
    return og_image(html, url)


def notify(item):
    if not (TOKEN and CHAT_ID):
        return
    text = f"[{item['source']}] {item['title']}\n{item['link']}"
    try:
        requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": text},
            timeout=15,
        )
    except requests.RequestException:
        pass


cfg = read("feeds.json", {"feeds": [], "keywords": []})
keywords = [k.lower() for k in cfg.get("keywords", [])]
first_run = not os.path.exists(SEEN_FILE)  # รอบแรกไม่ส่ง Telegram เพื่อกันข้อความท่วม
seen_list = read(SEEN_FILE, [])
seen = set(seen_list)
news = {i["link"]: i for i in read(NEWS_FILE, [])}

# ลบข่าวของฟีดที่ถูกลบออกจาก feeds.json แล้ว (ป้องกันกรณีไฟล์ feeds.json ว่างจนลบข่าวทั้งหมด)
for v in news.values():  # ล้างข่าวเก่าที่เก็บไว้ก่อนหน้า (entity และข้อความท้ายที่ไม่ต้องการ)
    v["title"], v["summary"] = clean(v.get("title")), clean(v.get("summary"))
names = {f.get("name") or f["url"] for f in cfg.get("feeds", [])}
if names:
    news = {k: v for k, v in news.items() if v.get("source") in names}

for feed in cfg.get("feeds", []):
    name = feed.get("name") or feed["url"]
    parsed = feedparser.parse(feed["url"])
    new = 0
    for e in parsed.entries:
        link = e.get("link")
        if not link or link in seen:
            continue
        title, summary = clean(e.get("title")), clean(e.get("summary"))
        item = {
            "title": title,
            "link": link,
            "source": feed.get("name") or feed["url"],
            "published": iso(e),
            "summary": summary,
            "severity": severity(title + " " + summary),
            "image": image(e),
        }
        news[link] = item
        seen.add(link)
        seen_list.append(link)
        new += 1
        if not first_run and any(k in (title + " " + summary).lower() for k in keywords):
            notify(item)
    status = getattr(parsed, "status", "-")
    warn = " (อ่านฟีดไม่สำเร็จ?)" if parsed.bozo and not parsed.entries else ""
    print(f"{name}: ฟีดมี {len(parsed.entries)} รายการ, ใหม่ {new}, HTTP {status}{warn}")

# ข่าวที่ฟีดไม่มีรูป: เปิดหน้าบทความหา og:image (ข่าวใหม่ก่อน, จำกัดจำนวนต่อรอบ, ลองข่าวละครั้งเดียว)
pending = sorted(
    (i for i in news.values() if not i.get("image") and not i.get("imgTried")),
    key=lambda i: i["published"],
    reverse=True,
)[:MAX_PAGE_FETCH]
found = 0
for item in pending:
    item["image"] = page_image(item["link"])
    item["imgTried"] = True
    found += bool(item["image"])
print(f"รูปประกอบ: ค้นหา {len(pending)} หน้า พบ {found} รูป")

items, per_source = [], {}
for i in sorted(news.values(), key=lambda i: i["published"], reverse=True):
    n = per_source.get(i["source"], 0)
    if n < PER_SOURCE:
        items.append(i)
        per_source[i["source"]] = n + 1
items = items[:MAX_ITEMS]
write(NEWS_FILE, items)
write(SEEN_FILE, seen_list[-3000:])
