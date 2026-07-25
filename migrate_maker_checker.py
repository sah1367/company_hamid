# migrate_maker_checker.py
# رفع کمبود «نبود کنترل دوگانهٔ تأیید (Maker-Checker)» — بررسی بین‌المللی ۲۰۲۶-۰۷-۲۲/۲۳.
# این اسکریپت را یک‌بار بعد از آپدیت کد اجرا کنید تا:
#   ۱) ستون جدید can_approve به جدول users اضافه شود (کاربران قدیمی: False)
#   ۲) دو جدول جدید approval_setting و pending_approval ساخته شوند
#   ۳) یک ردیف پیش‌فرض در approval_setting با آستانهٔ ۵۰۰ دالر ساخته شود
#
# idempotent است — اجرای دوباره خطا نمی‌دهد و ستون/ردیف تکراری نمی‌سازد.
#
# نکتهٔ فنی مهم: افزودن ستون can_approve باید با یک اتصال «خام» (بدون عبور از
# create_app()) انجام شود — چون خودِ create_app() در لحظهٔ راه‌اندازی یک
# User.query.count() اجرا می‌کند (برای ساخت ادمین پیش‌فرض در صورت نبود)، و مدل
# User در کد از قبل ستون can_approve را دارد؛ اگر این ستون هنوز در دیتابیس واقعی
# نباشد، همان کوئری اول با خطای «column does not exist» شکست می‌خورد و اصلاً به
# این اسکریپت نمی‌رسیم. به همین دلیل، این‌جا ابتدا مستقیماً و بدون create_app()
# با SQLAlchemy engine خام به دیتابیس وصل می‌شویم و ستون را اضافه می‌کنیم — و فقط
# بعد از آن create_app() را صدا می‌زنیم.
#
# اجرا: python migrate_maker_checker.py

from sqlalchemy import create_engine, inspect, text

from config import Config

db_url = Config.SQLALCHEMY_DATABASE_URI
engine = create_engine(db_url)
inspector = inspect(engine)

if 'users' not in inspector.get_table_names():
    print("جدول users هنوز وجود ندارد — به create_app()/db.create_all() اجازه می‌دهیم از صفر بسازد.")
else:
    user_columns = {c['name'] for c in inspector.get_columns('users')}
    if 'can_approve' not in user_columns:
        print("در حال افزودن ستون can_approve به جدول users ...")
        dialect_name = engine.dialect.name
        default_val = 'FALSE' if dialect_name == 'postgresql' else '0'
        with engine.begin() as conn:
            conn.execute(text(
                f'ALTER TABLE users ADD COLUMN can_approve BOOLEAN NOT NULL DEFAULT {default_val}'
            ))
        print("✅ ستون can_approve اضافه شد (همهٔ کاربران قدیمی: ندارد).")
    else:
        print("ستون can_approve از قبل موجود بود — رد شد.")

engine.dispose()

# فقط از این‌جا به بعد امن است که create_app() را صدا بزنیم — چون ستون can_approve
# (اگر لازم بود) همین الان اضافه شد و User.query دیگر خطا نمی‌دهد.
from app import create_app, db
from app import models  # noqa: F401  (برای اطمینان از بارگذاری همهٔ مدل‌ها در metadata)
from app.models import ApprovalSetting

app = create_app()

with app.app_context():
    print("در حال ساخت جدول‌های approval_setting و pending_approval (در صورت نبود) ...")
    db.create_all()

    setting = ApprovalSetting.query.first()
    if not setting:
        db.session.add(ApprovalSetting(threshold_usd=500))
        db.session.commit()
        print("✅ آستانهٔ پیش‌فرض تأییدیه ($۵۰۰) ثبت شد.")
    else:
        print(f"آستانهٔ تأییدیه از قبل تنظیم شده بود (${float(setting.threshold_usd):,.2f}) — رد شد.")

    print("🎉 اکنون از منوی «صفحه مدیریت» → «تأییدیه‌های حذف (Maker-Checker)» قابل استفاده است.")
    print("    برای اینکه یک کاربر بتواند تأیید/رد کند، از «تعریف کاربری» برایش")
    print("    «صلاحیت تأیید حذف‌های بالای آستانه» را فعال کنید (یا نقش مدیر کل بدهید).")
