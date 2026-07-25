# migrate_add_item_expiry.py
# این اسکریپت را یک بار بعد از آپدیت کد اجرا کنید تا ستون‌های جدید مربوط به
# تاریخ انقضای کالا روی جدول item اضافه شوند:
#   - expiry_date        (میلادی — فقط برای محاسبهٔ روزهای باقی‌مانده در پشت صحنه)
#   - expiry_j_year / expiry_j_month / expiry_j_day  (شمسی — همان الگویی که
#     بقیهٔ تاریخ‌های این برنامه، مثل ورود/خروج گدام، استفاده می‌کنند)
#
# اجرا: python migrate_add_item_expiry.py
#
# نکته: این اسکریپت idempotent است — اگر دوباره اجرا شود، ستون‌های موجود را
# نادیده می‌گیرد و خطا نمی‌دهد. روی PostgreSQL طراحی شده (مطابق بقیهٔ
# اسکریپت‌های migrate_*.py این پروژه) و از SQLite هم پشتیبانی محدود می‌کند.

from sqlalchemy import inspect, text

from app import create_app, db
from app import models  # noqa: F401  (برای اطمینان از بارگذاری همه مدل‌ها در metadata)

app = create_app()

NEW_COLUMNS = [
    ('expiry_date', 'DATE'),
    ('expiry_j_year', 'INTEGER'),
    ('expiry_j_month', 'INTEGER'),
    ('expiry_j_day', 'INTEGER'),
]

with app.app_context():
    engine = db.engine
    dialect_name = engine.dialect.name

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    if 'item' in existing_tables:
        existing_columns = {c['name'] for c in inspector.get_columns('item')}
        with engine.begin() as conn:
            for col_name, col_def in NEW_COLUMNS:
                if col_name in existing_columns:
                    print(f"⏭️  ستون {col_name} از قبل موجود است — رد شد.")
                    continue
                if dialect_name == 'postgresql':
                    conn.execute(text(f'ALTER TABLE item ADD COLUMN IF NOT EXISTS {col_name} {col_def}'))
                    print(f"✅ ستون {col_name} اضافه شد.")
                elif dialect_name == 'sqlite':
                    conn.execute(text(f'ALTER TABLE item ADD COLUMN {col_name} {col_def}'))
                    print(f"✅ ستون {col_name} اضافه شد.")
                else:
                    print(f"⚠️  دیتابیس {dialect_name} پشتیبانی نمی‌شود — ستون {col_name} را دستی اضافه کنید.")
    else:
        print("⚠️  جدول item پیدا نشد؛ db.create_all() آن را با ستون‌های جدید می‌سازد.")

    db.create_all()

    print("🎉 مهاجرت کامل شد. حالا می‌توانید تاریخ انقضا را به شمسی برای هر جنس ثبت کنید "
          "و ۱۰ روز قبل از انقضا، هشدار روی صفحه نمایش داده می‌شود.")
