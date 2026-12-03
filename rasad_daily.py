
import os
import json
import html
import hashlib
import re
import calendar

from pathlib import Path
from urllib.parse import quote, urlparse, parse_qs

import feedparser
import requests


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("CHAT_ID", "").strip()

STATE_FILE = Path("seen.json")
FEEDS_FILE = Path("feeds.json")

MAX_PER_RUN = int(os.getenv("MAX_PER_RUN", "20"))
LOOKBACK_HOURS = int(os.getenv("LOOKBACK_HOURS", "48"))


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


def google_news_rss(query):
    days = max(1, min(7, (LOOKBACK_HOURS + 23) // 24))
    q = quote(f"({query}) when:{days}d")
    return f"https://news.google.com/rss/search?q={q}&hl=fa&gl=IR&ceid=IR:fa"


def load_state():
    if not STATE_FILE.exists():
        return {"sent": []}

    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("sent"), list):
            return data
    except Exception as exc:
        print(f"State read warning: {exc}")

    return {"sent": []}


def save_state(state):
    state["sent"] = state.get("sent", [])[-5000:]
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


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


def clean_text(value):
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())


# ترجمه خودکار متن خارجی به فارسی با تلاش مجدد
def translate_to_persian(text):
    text = clean_text(text)

    if not text:
        return text, False

    # اگر متن از قبل فارسی یا عربی‌نویسه باشد، ترجمه لازم نیست
    if re.search(r"[\u0600-\u06FF]", text):
        return text, False

    headers = {
        "User-Agent": "Mozilla/5.0"
    }

    # ابتدا تشخیص خودکار و سپس تلاش با فرض زبان انگلیسی
    for source_lang in ("auto", "en"):
        try:
            response = requests.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": source_lang,
                    "tl": "fa",
                    "dt": "t",
                    "q": text,
                },
                headers=headers,
                timeout=25
            )

            response.raise_for_status()
            data = response.json()

            translated = "".join(
                part[0]
                for part in data[0]
                if part and part[0]
            ).strip()

            # فقط خروجی دارای حروف فارسی پذیرفته می‌شود
            if translated and re.search(r"[\u0600-\u06FF]", translated):
                print(f"Translation successful: {source_lang}")
                return translated, True

        except Exception as exc:
            print(f"Translation warning ({source_lang}): {exc}")

    print("Translation failed:", text[:100])

    return "ترجمه فارسی این بخش در دسترس نیست.", False


def is_google_url(url):
    try:
        host = urlparse(url).hostname or ""
        host = host.lower()
        return host == "google.com" or host.endswith(".google.com")
    except Exception:
        return False


# تبدیل لینک گوگل‌نیوز به لینک مستقیم
def resolve_news_link(link):
    if not link:
        return ""

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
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

        if is_google_url(final_url):
            params = parse_qs(urlparse(final_url).query)

            for key in ("url", "q"):
                values = params.get(key, [])
                if values and values[0].startswith(("http://", "https://")):
                    final_url = values[0]
                    break

        if is_google_url(final_url):
            patterns = [
                r"""<link\b[^>]*\brel=["']canonical["'][^>]*\bhref=["']([^"']+)""",
                r"""<meta\b[^>]*\bproperty=["']og:url["'][^>]*\bcontent=["']([^"']+)"""
            ]

            for pattern in patterns:
                match = re.search(pattern, response.text, re.IGNORECASE)

                if match:
                    candidate = html.unescape(match.group(1))

                    if candidate.startswith(("http://", "https://")):
                        if not is_google_url(candidate):
                            final_url = candidate
                            break

        if is_google_url(final_url):
            return ""

        parsed = urlparse(final_url)

        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return ""

        return final_url

    except Exception as exc:
        print(f"Link resolution failed: {exc}")
        return ""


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


# ساخت پیام و ترجمه خبرهای خارجی
def build_message(category, entry):
    original_title = clean_text(entry.get("title", "بدون عنوان"))
    original_summary = clean_text(entry.get("summary", ""))

    title, title_translated = translate_to_persian(original_title)
    summary, summary_translated = translate_to_persian(original_summary)

    link = entry.get("link", "").strip()

    source = ""

    if isinstance(entry.get("source"), dict):
        source = clean_text(entry["source"].get("title", ""))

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

    parts.append(f"🔎 منبع اصلی: {html.escape(source)}")

    if title_translated or summary_translated:
        parts.append("🌐 <i>ترجمه خودکار به فارسی</i>")

    if link:
        safe_link = html.escape(link, quote=True)
        parts.append(
            f'🔗 <a href="{safe_link}">متن کامل خبر در منبع اصلی</a>'
        )

    parts.append("<i>گردآوری خودکار گیتی رصد</i>")

    return "\n\n".join(parts)


def published_time(item):
    parsed_time = (
        item[1].get("published_parsed")
        or item[1].get("updated_parsed")
    )

    if parsed_time:
        return calendar.timegm(parsed_time)

    return 0


def main():
    if not BOT_TOKEN:
        raise RuntimeError("Secret با نام BOT_TOKEN تنظیم نشده است.")

    if not CHAT_ID:
        raise RuntimeError("Secret با نام CHAT_ID تنظیم نشده است.")

    state = load_state()
    sent = set(state.get("sent", []))
    candidates = []

    custom_feeds = {}

    if FEEDS_FILE.exists():
        try:
            custom_feeds = json.loads(
                FEEDS_FILE.read_text(encoding="utf-8")
            )
        except Exception as exc:
            print(f"Custom feeds warning: {exc}")

    for category, query in CATEGORIES.items():
        urls = custom_feeds.get(category) or [google_news_rss(query)]

        for feed_url in urls:
            try:
                parsed = feedparser.parse(feed_url)
            except Exception as exc:
                print(f"Feed error: {exc}")
                continue

            if getattr(parsed, "bozo", False) and not parsed.entries:
                print(f"RSS warning: {getattr(parsed, 'bozo_exception', '')}")
                continue

            for entry in parsed.entries[:5]:
                key = entry_key(entry)

                if key not in sent:
                    candidates.append((category, entry, key))

    candidates.sort(key=published_time, reverse=True)
    candidates = candidates[:MAX_PER_RUN]

    delivered = 0
    skipped = 0

    for category, entry, key in candidates:
        if key in sent:
            continue

        try:
            direct_link = resolve_news_link(entry.get("link", ""))

            if not direct_link:
                skipped += 1
                print(
                    "Skipped: Direct link unavailable - "
                    + clean_text(entry.get("title", ""))[:100]
                )
                continue

            entry["link"] = direct_link

            message = build_message(category, entry)
            telegram_send(message)

            sent.add(key)
            delivered += 1

            print(
                "Sent: "
                + clean_text(entry.get("title", ""))[:100]
            )

        except Exception as exc:
            print(f"Send failed: {exc}")

    state["sent"] = list(sent)
    save_state(state)

    print(
        f"Done. New stories sent: {delivered}; "
        f"candidates: {len(candidates)}; skipped: {skipped}"
    )


if __name__ == "__main__":
    main()
