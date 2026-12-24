# enova — دستیار پشتیبانی

سامانه پشتیبانی مبتنی بر **مشتری**، **سرویس** و **پاپ سایت**، همراه با **درخواست‌های
پشتیبانی**. هر سرویس فقط به یک مشتری تعلق دارد، یک مشتری می‌تواند چند سرویس داشته باشد
و هر سرویس مشخص می‌کند از کدام **پاپ سایت** (اختیاری) سرویس می‌گیرد.

برای هر درخواست پشتیبانی، مانیتورینگ PRTG روی IP رادیو مشتری (Station) و رادیو AP
خوانده می‌شود، مدل هوش مصنوعی وضعیت را با توجه به تاریخچهٔ همان سرویس تحلیل می‌کند و
نتیجه و اقدامات انجام‌شدهٔ کارشناس ثبت می‌شود.

> **نکته دربارهٔ به‌روزرسانی:** در اولین اجرای نسخهٔ `support_v2`، جدول‌های فرایندهای
> قدیمی به‌صورت خودکار حذف می‌شوند (حساب کارمندان حفظ می‌شود). این کار یک‌بار انجام
> می‌شود و در جدول `app_schema` ثبت می‌گردد. پیش از اجرا در صورت نیاز پشتیبان بگیرید:
>
> ```bash
> docker compose exec postgres pg_dump -U noc noc > backup.sql
> ```

---

## استقرار

```bash
cp .env.example .env
nano .env
docker compose up -d --build
docker compose logs -f api
```

وب روی `http://SERVER_IP:8000` بالا می‌آید. در اولین اجرا حساب مدیر از
`ADMIN_USERNAME` / `ADMIN_PASSWORD` ساخته می‌شود (اگر خالی باشند: `admin` و `admin123`).
پس از ورود، رمز را از «کارمندان» تغییر دهید.

---

## ساختار کد

```
backend/app/
  main.py            نقطه ورود FastAPI و ثبت روترها
  config.py          تنظیمات از .env
  database.py        موتور، نشست و مهاجرت یک‌بارهٔ ساختار قدیمی
  models/models.py   مدل‌های داده
  api/
    common.py        قالب‌ها و کنترل دسترسی نقش‌محور
    panels.py        ورود، داشبورد، مشتریان، پاپ سایت‌ها، سرویس‌ها، کارمندان، گزارش‌ها
    support.py       صفحهٔ اتصالات، تست اتصال و گفتگو با مدل
    support_cases.py مسیرهای درخواست پشتیبانی
    webhooks.py      وب‌هوک تلگرام
  core/
    auth.py          احراز هویت و حساب کارمندان
    security.py      هش رمز (PBKDF2-HMAC-SHA256)
    customers.py     اعتبارسنجی و CRUD مشتریان
    popsites.py      اعتبارسنجی و CRUD پاپ سایت‌ها
    services.py      اعتبارسنجی و CRUD سرویس‌ها و IPها
    reports.py       آمار داشبورد و گزارش‌ها
    assistant.py     خلاصهٔ داده و گفتگو با مدل
    support_cases.py باز کردن درخواست، خواندن PRTG، تحلیل مدل و ثبت نتیجه
  integrations/
    prtg.py          کانکتور PRTG
    ai.py            کلاینت مدل سازگار با OpenAI
    telegram.py      اطلاع‌رسانی و وب‌هوک تلگرام
  web/
    templates/       قالب‌های Jinja2 (فارسی و RTL)
    static/style.css
```

---

## ساختار داده

### مشتریان (`customers`)

جدول `customers` هر دو نوع مشتری را با ستون `type` نگه می‌دارد
(`legal` = حقوقی/شرکتی، `individual` = حقیقی/شخصی) و هر مشتری یک **کد یکتا** (`code`) دارد.

| نوع | فیلدها |
|---|---|
| حقوقی (شرکتی) | نام شرکت، نام مستعار شرکت، شخص فنی، شخص، شماره تماس، شناسه ملی، آدرس، تاریخ ثبت، کد اقتصادی، کد پستی، کد ثبت، وضعیت، Created On |
| حقیقی (شخصی) | نام کامل، First Name، Middle Name، Last Name، نام مستعار، شماره همراه، نام شرکت، شماره محل کار، جنسیت، آدرس، شغل، کد پستی، کد ملی، نام پدر، Created On |

فیلدهای مشترک: کد مشتری، وضعیت، نام مستعار، شناسه ملی/کد ملی، آدرس، کد پستی.

### پاپ سایت‌ها (`pop_sites`)

نام، آدرس، لوکیشن، شخص مسئول، شماره همراه، نوع لینک، IP AP، IP Station، IP Switch.

### سرویس‌ها (`services`)

هر رکورد به یک مشتری (`customer_id`) و به‌صورت اختیاری به یک پاپ سایت
(`pop_site_id`) وصل است. فیلدها: Code (یکتا و همسان با CRM)، Created On، شماره بایگانی،
فیزیک قرارداد، بستر ارتباطی، نوع سرویس، پهنای باند (مگ)، تعداد IP، شروع سرویس،
تأیید فنی، تأییدیه فروش، تأیید مالی، ریسلر، IP Station (یکتا)، IP رادیو AP،
Radio Station Model، AP مالکیت، Station مالکیت، آدرس، شماره فرم.

- **IP استاتیک** در جدول `service_ips` ذخیره می‌شود؛ تعدادش نامحدود است.
- **IP Station** سرویس در خود سرویس و با محدودیت یکتا ذخیره می‌شود.
- **Code** مشتری و سرویس هر دو یکتا هستند و تکرارشان خطا می‌دهد.

### درخواست‌های پشتیبانی (`support_tickets`، `support_checks`)

- `support_tickets`: سرویس، مشتری، کارمند ثبت‌کننده، موضوع، شرح مشکل، وضعیت
  (`open` / `in_progress` / `resolved`)، نتیجهٔ نهایی، اقدامات انجام‌شده و زمان‌ها.
- `support_checks`: هر بار بررسی مانیتورینگ برای یک درخواست — موفقیت خواندن PRTG،
  تحلیل مدل/قاعده‌محور، عکس لحظه‌ای وضعیت سنسورها (JSON) و زمان بررسی.

### کارمندان و گفتگو (`employees`، `chat_messages`)

کارمند با نقش `admin` یا `agent`؛ گفتگوی هر کارمند با مدل در `chat_messages`
(`user` / `assistant`) ذخیره می‌شود.

---

## اتصال‌های بیرونی

| اتصال | کاربرد | کلیدهای تنظیم |
|---|---|---|
| PRTG | خواندن سنسورها روی IP Station و IP رادیو AP برای درخواست‌های پشتیبانی | `PRTG_URL`، `PRTG_API_TOKEN` یا `PRTG_USERNAME`/`PRTG_PASSHASH` یا `PRTG_USERNAME`/`PRTG_PASSWORD` |
| مدل هوش مصنوعی | گفتگو با دستیار، تحلیل درخواست‌ها و پاسخ خودکار تلگرام | `LLM_GATEWAY_1_BASE_URL`، `LLM_GATEWAY_1_MODEL`، `LLM_GATEWAY_1_API_KEY` |
| تلگرام | اطلاع‌رسانی به کارشناسان (`TELEGRAM_ADMIN_CHAT_IDS`) و چت با مدل | `TELEGRAM_BOT_TOKEN`، `TELEGRAM_ADMIN_CHAT_IDS`، `TELEGRAM_WEBHOOK_SECRET` (اختیاری) |

صفحهٔ `/admin/integrations` وضعیت هر اتصال را نشان می‌دهد و «تست اتصال» دارد.
وب‌هوک چت تلگرام روی `/api/telegram/webhook/{secret}` است و مسیر کامل آن در همان
صفحه نمایش داده می‌شود؛ پیام‌های دریافتی با مدل هوش مصنوعی پاسخ داده می‌شوند.

---

## پنل‌ها و مسیرها

| پنل | امکانات |
|---|---|
| مدیر (`/admin`) | داشبورد، گزارش‌ها، مدیریت کامل مشتریان (حقوقی/حقیقی)، پاپ سایت‌ها، سرویس‌ها و IPها، درخواست‌های پشتیبانی، گفتگو با دستیار، وضعیت اتصالات، مدیریت کارمندان |
| کارمند پشتیبانی (`/agent`) | داشبورد، جستجو و مشاهدهٔ مشتریان، سرویس‌ها و پاپ سایت‌ها، درخواست‌های پشتیبانی، گفتگو با دستیار |

ورود با نام کاربری و رمز کارمندی است و هر نقش به پنل خودش هدایت می‌شود.

- `/` → هدایت بر اساس نقش
- `/login`، `/logout`
- `/admin`، `/admin/reports`، `/admin/employees`، `/admin/integrations`، `/admin/chat`
- `/admin/customers`، `/admin/customers/new`، `/admin/customers/{id}`، `/admin/customers/{id}/edit`
- `/admin/pop-sites`، `/admin/pop-sites/new`، `/admin/pop-sites/{id}`، `/admin/pop-sites/{id}/edit`
- `/admin/services`، `/admin/services/new`، `/admin/services/{id}`، `/admin/services/{id}/edit`
- `/agent`، `/agent/customers`، `/agent/services`، `/agent/pop-sites`، `/agent/chat`
- `/support`، `/support/new`، `/support/{id}` (POST: `/support`، `/support/{id}/check`، `/support/{id}/resolve`)
- `/api/telegram/webhook/{secret}` (POST)

---

## پشتیبان‌گیری

```bash
docker compose exec postgres pg_dump -U noc noc > backup.sql
```

---

## گیت و گیت‌هاب

مخزن روی گیت‌هاب نگهداری می‌شود (شاخهٔ اصلی: `main`). فایل `.env` و پوشه‌های محلی
مثل `.freebuff/` با `.gitignore` کنار گذاشته می‌شوند و هرگز کامیت نمی‌شوند؛ فقط
`.env.example` در مخزن است.

```bash
git switch -c feature/نام-تغییر      # شاخهٔ جدید برای هر تغییر
git add -A && git commit -m "توضیح تغییر"
git push -u origin feature/نام-تغییر  # سپس Pull Request و ادغام در main
```

روی سرور عملیاتی بعد از ادغام:

```bash
git pull origin main
docker compose up -d --build
```

### نسخه‌ها و بازگشت (Rollback)

برای هر نسخهٔ پایدار یک تگ می‌زنیم تا همیشه بتوانیم به آن برگردیم:

```bash
git tag -a v1.2.0 -m "توضیح نسخه"
git push origin v1.2.0
```

فهرست نسخه‌ها: `git tag -l` یا صفحهٔ Tags در گیت‌هاب.

اگر نسخهٔ جدید مشکل داشت، روی سرور به نسخهٔ قبلی برگردید:

```bash
git fetch --tags
git checkout v1.1.0
docker compose up -d --build
```

برای برگشت به آخرین نسخهٔ `main`: `git checkout main && git pull origin main`.

پیش از هر بازگشت، از دیتابیس بکاپ بگیرید (بخش «بکاپ» در بالا).
