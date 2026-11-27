import os, json, sqlite3
from datetime import datetime
import feedparser
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
DB = "rasad.db"

def db_init():
    with sqlite3.connect(DB) as c:
        c.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, category TEXT, title TEXT, link TEXT UNIQUE, summary TEXT, created TEXT)")

def is_admin(uid):
    return uid in ADMIN_IDS

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("این ربات خصوصی است.")
        return
    await update.message.reply_text("گیتی رصد آماده است.\n/collect جمع‌آوری RSS\n/latest آخرین موارد")

async def collect(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    with open("feeds.json", encoding="utf-8") as f:
        feeds = json.load(f)
    count = 0
    with sqlite3.connect(DB) as c:
        for cat, urls in feeds.items():
            for url in urls:
                parsed = feedparser.parse(url)
                for entry in parsed.entries[:30]:
                    title = entry.get("title", "(بدون عنوان)")
                    link = entry.get("link", "")
                    summary = entry.get("summary", "")
                    try:
                        c.execute("INSERT INTO items(category,title,link,summary,created) VALUES(?,?,?,?,?)",
                                  (cat,title,link,summary,datetime.utcnow().isoformat()))
                        count += 1
                    except sqlite3.IntegrityError:
                        pass
    await update.message.reply_text(f"جمع‌آوری تمام شد. {count} خبر تازه ذخیره شد.\nمنابع RSS باید در feeds.json اضافه شوند.")

async def latest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    with sqlite3.connect(DB) as c:
        rows = c.execute("SELECT category,title,link FROM items ORDER BY id DESC LIMIT 10").fetchall()
    if not rows:
        await update.message.reply_text("هنوز خبری ذخیره نشده. ابتدا /collect را اجرا کنید.")
        return
    for cat,title,link in rows:
        msg = f"🗂 {cat}\n{title}\n{link}"
        await update.message.reply_text(msg[:4000])

def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN در متغیرهای محیطی تنظیم نشده است.")
    db_init()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("collect", collect))
    app.add_handler(CommandHandler("latest", latest))
    app.run_polling()

if __name__ == "__main__":
    main()
