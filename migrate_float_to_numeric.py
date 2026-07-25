# migrate_float_to_numeric.py
# این اسکریپت را یک بار روی دیتابیس فعلی (PostgreSQL) اجرا کنید تا نوع تمام ستون‌های
# پولی/عددی از FLOAT (دقت اعشاری IEEE-754، مستعد خطای گرد کردن) به NUMERIC(18,6)
# (دقت ثابت اعشاری، دقیقاً همان چیزی که در حسابداری لازم است) تغییر کند.
#
# اجرا: python migrate_float_to_numeric.py
#
# نکته‌های مهم:
#   ۱) این اسکریپت فقط روی PostgreSQL کار می‌کند (چون SQLite اصلاً از ALTER COLUMN TYPE
#      پشتیبانی نمی‌کند و ستون‌هایش را بدون توجه به نوع اعلام‌شده ذخیره می‌کند).
#   ۲) قبل از اجرا حتماً از دیتابیس یک نسخه پشتیبان بگیرید (از صفحه «پشتیبان گیری»).
#   ۳) این اسکریپت idempotent است — اگر دوباره اجرا شود، ستون‌هایی که از قبل NUMERIC
#      هستند را نادیده می‌گیرد و خطا نمی‌دهد.
#   ۴) مقادیر موجود در دیتابیس (که از قبل به‌صورت float ذخیره شده بودند) به همان مقدار
#      نزدیک‌ترین NUMERIC(18,6) تبدیل می‌شوند — این خودش گرد کردن نهایی و یک‌باره‌ای
#      است که از این پس دیگر تکرار نمی‌شود (بر خلاف FLOAT که هر بار خواندن/نوشتن
#      امکان انباشت خطای جدید را داشت).

import sys
from sqlalchemy import Numeric, inspect, text

from app import create_app, db
from app import models  # noqa: F401  (برای اطمینان از بارگذاری همه مدل‌ها در metadata)

app = create_app()

with app.app_context():
    engine = db.engine
    dialect_name = engine.dialect.name

    if dialect_name != 'postgresql':
        print(f"⚠️  این دیتابیس {dialect_name} است، نه PostgreSQL.")
        print("    تغییر نوع ستون (ALTER COLUMN TYPE) روی SQLite پشتیبانی نمی‌شود.")
        print("    اگر روی PostgreSQL هستید، مطمئن شوید DATABASE_URL درست تنظیم شده است.")
        sys.exit(1)

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    altered = 0
    skipped_missing_table = 0
    already_ok = 0
    errors = []

    with engine.begin() as conn:
        for table in db.metadata.sorted_tables:
            if table.name not in existing_tables:
                # جدول جدید است (مثلاً account/journal_entry) — با db.create_all() ساخته می‌شود
                skipped_missing_table += 1
                continue

            existing_columns = {c['name']: c for c in inspector.get_columns(table.name)}

            for column in table.columns:
                if not isinstance(column.type, Numeric):
                    continue
                col_info = existing_columns.get(column.name)
                if not col_info:
                    continue  # ستون جدید در جدول موجود — db.create_all() آن را اضافه می‌کند، اینجا کاری نداریم

                current_type = str(col_info['type']).upper()
                if current_type.startswith('NUMERIC') or current_type.startswith('DECIMAL'):
                    already_ok += 1
                    continue

                sql = (
                    f'ALTER TABLE "{table.name}" '
                    f'ALTER COLUMN "{column.name}" TYPE NUMERIC(18, 6) '
                    f'USING "{column.name}"::numeric'
                )
                try:
                    conn.execute(text(sql))
                    altered += 1
                    print(f"✅ {table.name}.{column.name}: {current_type} → NUMERIC(18, 6)")
                except Exception as e:
                    errors.append((table.name, column.name, str(e)))
                    print(f"❌ خطا در {table.name}.{column.name}: {e}")

    print("\n----------------------------------------")
    print(f"ستون‌های تغییریافته: {altered}")
    print(f"از قبل NUMERIC بودند: {already_ok}")
    print(f"جدول‌های جدید (نیاز به db.create_all دارند، نه این اسکریپت): {skipped_missing_table}")
    if errors:
        print(f"⚠️  {len(errors)} خطا رخ داد — لطفاً بالا را بررسی کنید.")
    else:
        print("🎉 همه ستون‌های پولی با موفقیت به NUMERIC(18,6) تبدیل شدند.")
