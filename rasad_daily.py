import os
import json
import html
import hashlib
from pathlib import Path
from datetime import datetime, timezone, timedelta
from urllib.parse import quote

import feedparser
import requests

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("CHAT_ID", "").strip()
STATE_FILE = Path("seen.json")
FEEDS_FILE = Path("feeds.json")
MAX_PER_RUN = int(os.getenv("MAX_PER_RUN", "20"))
LOOKBACK_HOURS = int(os.getenv("LOOKBACK_HOURS", "48"))

CATEGORIES = {
    "سینما و تلویزیون": 'سینما OR فیلم OR سریال OR تلویزیون OR بازیگر',
    "تئاتر": 'تئاتر OR نمایش OR کارگردان تئاتر',
    "موسیقی": 'موسیقی OR کنسرت OR خواننده OR آلبوم',
    "عکاسی و هنرهای تجسمی": 'عکاسی OR عکاس OR نقاشی OR تصویرسازی OR گرافیک OR هنرهای تجسمی OR پوستر',
    "کتاب و ادبیات": 'کتاب OR ادبیات OR نویسنده OR شعر OR رمان',
    "میراث فرهنگی": 'میراث فرهنگی OR موزه OR باستان شناسی OR صنایع دستی',
    "فرهنگ و جامعه": 'فرهنگ OR رویداد فرهنگی OR هنر ایران',
    "جشنواره‌ها و رویدادها": 'جشنواره هنری OR جشنواره فیلم OR نمایشگاه هنری OR بینال OR فستیوال',
    "هنرمندان": 'هنرمند OR بزرگداشت هنرمند OR درگذشت هنرمند OR گفت‌وگو هنرمند',
}

def google_news_rss(query: str) -> str:
    q = quote(f"({query}) when:{max(1, min(7, (LOOKBACK_HOURS + 23) // 24))}d")
    return f"https://news.google.com/rss/search?q={q}&hl=fa&gl=IR&ceid=IR:fa"

def load_state():
    if not STATE_FILE.exists():
        return {"sent": []}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("sent"), list):
            return data
    except Exception:
        pass
    return {"sent": []}

def save_state(state):
    # Keep a bounded history so the state file stays small.
    state["sent"] = state.get("sent", [])[-5000:]
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

def entry_key(entry):
    link = entry.get("link", "").strip()
    if link:
        return hashlib.sha256(link.encode("utf-8")).hexdigest()
    raw = (entry.get("title", "") + entry.get("published", "")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()

def clean_text(value):
    text = html.unescape(str(value or ""))
    # Remove HTML tags conservatively.
    import re
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())

def telegram_send(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload}")
    return True

def build_message(category, entry):
    title = clean_text(entry.get("title", "بدون عنوان"))
    summary = clean_text(entry.get("summary", ""))
    link = entry.get("link", "").strip()
    source = ""
    if isinstance(entry.get("source"), dict):
        source = clean_text(entry["source"].get("title", ""))
    if not source:
        source = "منبع خبری"
    if len(summary) > 650:
        summary = summary[:647].rstrip() + "..."
    # Google News summaries may include the source name; keep it short.
    parts = [
        f"📰 <b>{html.escape(category)}</b>",
        f"<b>{html.escape(title[:350])}</b>",
    ]
    if summary:
        parts.append(html.escape(summary))
    parts.append(f"🔎 {html.escape(source)}")
    if link:
        safe_link = html.escape(link, quote=True)
        parts.append(f'🔗 <a href="{safe_link}">متن کامل خبر</a>')
    parts.append("<i>گردآوری خودکار گیتی رصد</i>")
    return "\n\n".join(parts)

def main():
    if not BOT_TOKEN:
        raise RuntimeError("Secret با نام BOT_TOKEN در GitHub تنظیم نشده است.")
    if not CHAT_ID:
        raise RuntimeError("Secret با نام CHAT_ID در GitHub تنظیم نشده است.")

    state = load_state()
    sent = set(state.get("sent", []))
    candidates = []

    # Use editable feeds.json if it contains non-empty RSS URLs.
    custom_feeds = {}
    if FEEDS_FILE.exists():
        try:
            custom_feeds = json.loads(FEEDS_FILE.read_text(encoding="utf-8"))
        except Exception:
            custom_feeds = {}

    for category, query in CATEGORIES.items():
        urls = custom_feeds.get(category) or [google_news_rss(query)]
        for feed_url in urls:
            parsed = feedparser.parse(feed_url)
            if getattr(parsed, "bozo", False) and not parsed.entries:
                print(f"RSS warning for {category}: {getattr(parsed, 'bozo_exception', 'unknown error')}")
                continue
            for entry in parsed.entries[:5]:
                key = entry_key(entry)
                if key in sent:
                    continue
                candidates.append((category, entry, key))

    # Newest first, while limiting the number of entries collected per category above.
    def published_time(item):
        parsed_time = item[1].get("published_parsed") or item[1].get("updated_parsed")
        if parsed_time:
            import calendar
            return calendar.timegm(parsed_time)
        return 0

    candidates.sort(key=published_time, reverse=True)
    candidates = candidates[:MAX_PER_RUN]
    delivered = 0
    for category, entry, key in candidates:
        if key in sent:
            continue
        try:
            telegram_send(build_message(category, entry))
            sent.add(key)
            delivered += 1
            print(f"Sent: {clean_text(entry.get('title', ''))[:100]}")
        except Exception as exc:
            print(f"Send failed: {exc}")

    state["sent"] = list(sent)
    save_state(state)
    print(f"Done. New stories sent: {delivered}; candidates: {len(candidates)}")

if __name__ == "__main__":
    main()
