این فایل‌ها را به ریشه مخزن giti-rasad اضافه کنید:
- rasad_daily.py
- feeds.json (نسخه فعلی را جایگزین کنید)
- .github/workflows/rasad.yml (داخل این مسیر)

در GitHub: Settings > Secrets and variables > Actions > New repository secret
دو secret بسازید:
BOT_TOKEN = توکن BotFather (محرمانه)
ADMIN_CHAT_ID = شناسه عددی حساب تلگرام مدیر

فایل feeds.json فعلاً منابع RSS خالی دارد. قبل از اجرا، آدرس RSS منابع خبری را به دسته‌ها اضافه کنید.
