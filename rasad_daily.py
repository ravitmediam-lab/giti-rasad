import os, json, re, html, requests, feedparser

TOKEN = os.environ['BOT_TOKEN']
CHAT_ID = os.environ['ADMIN_CHAT_ID']

with open('feeds.json', encoding='utf-8') as f:
    feeds = json.load(f)

def clean(s):
    s = re.sub(r'<[^>]+>', ' ', s or '')
    s = html.unescape(s)
    return re.sub(r'\s+', ' ', s).strip()

news = []
for category, urls in feeds.items():
    for url in urls:
        try:
            parsed = feedparser.parse(url)
            for entry in parsed.entries[:8]:
                title = clean(entry.get('title', ''))
                link = entry.get('link', '')
                summary = clean(entry.get('summary', ''))[:350]
                if title and link:
                    news.append((category, title, link, summary))
        except Exception:
            pass

if not news:
    message = 'گیتی رصد اجرا شد، اما هنوز منبع RSS در feeds.json تنظیم نشده یا منابع در دسترس نبودند.'
    requests.post(f'https://api.telegram.org/bot{TOKEN}/sendMessage', data={'chat_id': CHAT_ID, 'text': message}, timeout=30).raise_for_status()
else:
    # ارسال دسته‌بندی‌شده، با سقف پیام تلگرام
    chunks, current = [], '🛰️ گیتی رصد | گزارش روزانه\n\n'
    for cat, title, link, summary in news:
        item = f'📂 {cat}\n📰 {title}\n{summary}\n🔗 {link}\n\n'
        if len(current) + len(item) > 3800:
            chunks.append(current); current = ''
        current += item
    if current.strip(): chunks.append(current)
    for chunk in chunks:
        requests.post(f'https://api.telegram.org/bot{TOKEN}/sendMessage', data={'chat_id': CHAT_ID, 'text': chunk}, timeout=30).raise_for_status()
