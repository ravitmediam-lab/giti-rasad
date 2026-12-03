
import os
import json
import html
import hashlib
import re
import calendar

from pathlib import Path
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, urlparse, parse_qs

import feedparser
import requests


# تنظیمات ربات تلگرام
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("CHAT_ID", "").strip()

STATE_FILE = Path("seen.json")
FEEDS_FILE = Path("feeds.json")

MAX_PER_RUN = int(os.getenv("MAX_PER_RUN", "20"))
LOOKBACK_HOURS = int(os.getenv("LOOKBACK_HOURS", "48"))


# دسته‌بندی‌های خبری گیتی رصد
CATEGORIES = {
    "سینما و تلویزیون": "سینما OR فیلم OR سریال OR تلویزیون OR بازیگر",
    "تئاتر": "تئاتر OR نمایش OR کارگردان تئاتر",
    "موسیقی": "موسیقی OR کنسرت OR خواننده OR آلبوم",
    "عکاسی و هنرهای تجسمی": "عکاسی OR عکاس OR نقاشی OR تصویرسازی OR گرافیک OR هنرهای تجسمی OR پوستر",
    "کتاب و ادبیات": "کتاب OR ادبیات OR نویسنده OR شعر OR رمان",
    "میراث فرهنگی": "میراث فرهنگی OR موزه OR باستان شناسی OR صنایع دستی",
    "فرهنگ و جامعه": "فرهنگ OR رویداد فرهنگی OR هنر ایران",
    "جشنواره‌ها و رویدادها": "جشنواره هنری OR جشنواره فیلم OR نمایشگاه هنری OR بینال OR فستیوال",
    "هنرمندان": "هنرمند OR بزرگداشت هنرمند OR درگذشت هنرمند OR گفت‌وگو هنرمند",
}


# ساخت آدرس RSS گوگل‌نیوز
def google_news_rss(query):
    days = max(1, min(7, (LOOKBACK_HOURS + 23) // 24))
    q = quote(f"({query}) when:{days}d")

    return (
        "https://news.google.com/rss/search?"
        f"q={q}&hl=fa&gl=IR&ceid=IR:fa"
    )


# خواندن سوابق خبرهای ارسال‌شده
def load_state():
    if not STATE_FILE.exists():
        return {"sent": []}

    try:
        data = json.loads(
            STATE_FILE.read_text(encoding="utf-8")
        )

        if isinstance(data, dict) and isinstance(data.get("sent"), list):
            return data

    except Exception as exc:
        print(f"State read warning: {exc}")

    return {"sent": []}


# ذخیره سوابق
def save_state(state):
    state["sent"] = state.get("sent", [])[-5000:]

    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


# شناسه یکتای خبر
def entry_key(entry):
    link = entry.get("link", "").strip()

    if link:
        raw = link.encode("utf-8")
    else:
        raw = (
            entry.get("title", "") +
            entry.get("published", "")
        ).encode("utf-8")

    return hashlib.sha256(raw).hexdigest()


# پاک‌سازی متن
def clean_text(value):
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)

    return " ".join(text.split())


# بررسی دامنه گوگل
def is_google_url(url):
    try:
        host = urlparse(url).hostname or ""
        host = host.lower()

        return host == "google.com" or host.endswith(".google.com")

    except Exception:
        return False


# تبدیل لینک گوگل‌نیوز به لینک مستقیم خبرگزاری
def resolve_news_link(link):
    if not link:
        return ""

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0 Safari/537.36"
        )
    }

    try:
        response = requests.get(
            link,
            headers=headers,
            allow_redirects=True,
            timeout=25
        )

        response.raise_for_status()

        final_url = response.url

        # بررسی پارامترهای احتمالی لینک واسطه
        if is_google_url(final_url):
            params = parse_qs(urlparse(final_url).query)

            for key in ("url", "q"):
                values = params.get(key, [])

                if values and values[0].startswith(("http://", "https://")):
                    final_url = values[0]
                    break

        # بررسی آدرس canonical و og:url
        if is_google_url(final_url):
            patterns = [
                r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)',
                r'<meta[^>]+property=["\']og:url["\'][^>]+content=["\']([^"\']+)'
            ]

            for pattern in patterns:
                match = re.search(
                    pattern,
                    response.text,
                    re.IGNORECASE
                )

                if match:
                    candidate = html.unescape(match.group(1))

                    if candidate.startswith(("http://", "https://")):
                        if not is_google_url(candidate):
                            final_url = candidate
                            break

        # لینک گوگل نباید به مخاطب ارسال شود
        if is_google_url(final_url):
            print(f"Google link could not be resolved: {link[:100]}")
            return ""

        parsed = urlparse(final_url)

        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return ""

        return final_url

    except Exception as exc:
        print(f"Link resolution failed: {exc}")
        return ""


# ارسال پیام به تلگرام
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


# ساخت پیام خبری
def build_message(category, entry):
    title = clean_text(entry.get("title", "بدون عنوان"))
    summary = clean_text(entry.get("summary", ""))
    link = entry.get("link", "").strip()

    source = ""

    if isinstance(entry.get("source"), dict):
        source = clean_text(
            entry["source"].get("title", "")
        )

    if not source:
        source = "منبع خبری"

    if len(summary) > 650:
        summary = summary[:647].rstrip() + "..."

    parts = [
        f"📰 <b>{html.escape(category)}</b>",
        f"<b>{html.escape(title[:350])}</b>",
    ]

    if summary:
        parts.append(html.escape(summary))

    parts.append(f"🔎 {html.escape(source)}")

    if link:
        safe_link = html.escape(link, quote=True)

        parts.append(
            f'🔗 <a href="{safe_link}">متن کامل خبر</a>'
        )

    parts.append("<i>گردآوری خودکار گیتی رصد</i>")

    return "\n\n".join(parts)


# زمان انتشار خبر
def published_time(item):
    parsed_time = (
        item[1].get("published_parsed")
        or item[1].get("updated_parsed")
    )

    if parsed_time:
        return calendar.timegm(parsed_time)

    return 0


# اجرای اصلی ربات
def main():

    if not BOT_TOKEN:
        raise RuntimeError(
            "Secret با نام BOT_TOKEN در GitHub تنظیم نشده است."
        )

    if not CHAT_ID:
        raise RuntimeError(
            "Secret با نام CHAT_ID در GitHub تنظیم نشده است."
        )

    state = load_state()
    sent = set(state.get("sent", []))

    candidates = []

    # خواندن منابع خبری سفارشی
    custom_feeds = {}

    if FEEDS_FILE.exists():
        try:
            custom_feeds = json.loads(
                FEEDS_FILE.read_text(encoding="utf-8")
            )

        except Exception as exc:
            print(f"Custom feeds warning: {exc}")

    # دریافت خبرها از دسته‌بندی‌ها
    for category, query in CATEGORIES.items():

        urls = custom_feeds.get(category) or [
            google_news_rss(query)
        ]

        for feed_url in urls:

            try:
                parsed = feedparser.parse(feed_url)

            except Exception as exc:
                print(f"Feed error for {category}: {exc}")
                continue

            if getattr(parsed, "bozo", False) and not parsed.entries:
                print(
                    f"RSS warning for {category}: "
                    f"{getattr(parsed, 'bozo_exception', 'unknown error')}"
                )
                continue

            for entry in parsed.entries[:5]:

                key = entry_key(entry)

                if key in sent:
                    continue

                candidates.append(
                    (category, entry, key)
                )

    # مرتب‌سازی خبرها از جدید به قدیم
    candidates.sort(
        key=published_time,
        reverse=True
    )

    candidates = candidates[:MAX_PER_RUN]

    delivered = 0
    skipped = 0

    # ارسال خبرها
    for category, entry, key in candidates:

        if key in sent:
            continue

        try:
            original_link = entry.get("link", "").strip()

            direct_link = resolve_news_link(original_link)

            if not direct_link:
                skipped += 1
                print(
                    "Skipped: Direct link unavailable - "
                    + clean_text(entry.get("title", ""))[:100]
                )
                continue

            entry["link"] = direct_link

            telegram_send(
                build_message(category, entry)
            )

            sent.add(key)
            delivered += 1

            print(
                "Sent: "
                + clean_text(entry.get("title", ""))[:100]
            )

        except Exception as exc:
            print(f"Send failed: {exc}")

    # ذخیره سوابق ارسال
    state["sent"] = list(sent)
    save_state(state)

    print(
        f"Done. New stories sent: {delivered}; "
        f"candidates: {len(candidates)}; "
        f"skipped: {skipped}"
    )


if __name__ == "__main__":
    main()
