# migrate_add_asset_depreciation.py
# این اسکریپت را یک بار بعد از آپدیت کد اجرا کنید تا:
#   ۱) ستون‌های جدید مربوط به استهلاک/فروش روی جدول fixed_asset اضافه شوند
#      (accumulated_depreciation_usd, last_depreciation_date, disposal_proceeds_usd,
#       disposal_bank_id, disposal_gain_loss_usd)
#   ۲) جدول جدید fixed_asset_depreciation (سند‌های استهلاک) ساخته شود
#   ۳) دو حساب جدید «سود فروش دارایی ثابت» (۴۹۵۰) و «زیان فروش دارایی ثابت» (۶۹۵۰)
#      به کدینگ حساب‌ها اضافه شوند (حساب‌های ۱۵۰۰/۱۵۹۰/۶۹۰۰ از قبل موجود بودند)
#
# اجرا: python migrate_add_asset_depreciation.py
#
# نکته: این اسکریپت idempotent است — اگر دوباره اجرا شود، ستون‌ها/حساب‌های موجود را
# نادیده می‌گیرد و خطا نمی‌دهد. روی PostgreSQL طراحی شده (مطابق بقیهٔ اسکریپت‌های
# migrate_*.py این پروژه).

from sqlalchemy import inspect, text

from app import create_app, db
from app import ledger
from app import models  # noqa: F401  (برای اطمینان از بارگذاری همه مدل‌ها در metadata)

app = create_app()

NEW_COLUMNS = [
    ('accumulated_depreciation_usd', 'NUMERIC(18,6) DEFAULT 0'),
    ('last_depreciation_date', 'DATE'),
    ('disposal_proceeds_usd', 'NUMERIC(18,6) DEFAULT 0'),
    ('disposal_bank_id', 'INTEGER REFERENCES bank(id)'),
    ('disposal_gain_loss_usd', 'NUMERIC(18,6)'),
]

with app.app_context():
    engine = db.engine
    dialect_name = engine.dialect.name

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    if 'fixed_asset' in existing_tables:
        existing_columns = {c['name'] for c in inspector.get_columns('fixed_asset')}
        with engine.begin() as conn:
            for col_name, col_def in NEW_COLUMNS:
                if col_name in existing_columns:
                    print(f"⏭️  ستون {col_name} از قبل موجود است — رد شد.")
                    continue
                if dialect_name == 'postgresql':
                    conn.execute(text(f'ALTER TABLE fixed_asset ADD COLUMN IF NOT EXISTS {col_name} {col_def}'))
                    print(f"✅ ستون {col_name} اضافه شد.")
                elif dialect_name == 'sqlite':
                    # SQLite از REFERENCES در ALTER TABLE ADD COLUMN پشتیبانی محدود دارد؛
                    # نوع ستون را ساده می‌گیریم چون SQLite به‌هرحال نوع اعلام‌شده را اجرا نمی‌کند.
                    simple_def = col_def.split(' REFERENCES')[0]
                    conn.execute(text(f'ALTER TABLE fixed_asset ADD COLUMN {col_name} {simple_def}'))
                    print(f"✅ ستون {col_name} اضافه شد.")
                else:
                    print(f"⚠️  دیتابیس {dialect_name} پشتیبانی نمی‌شود — ستون {col_name} را دستی اضافه کنید.")
    else:
        print("⚠️  جدول fixed_asset پیدا نشد؛ db.create_all() آن را با تمام ستون‌های جدید می‌سازد.")

    print("در حال ساخت جدول‌های جدید (fixed_asset_depreciation و ...) در صورت نبود ...")
    db.create_all()

    print("در حال ثبت حساب‌های جدید (سود/زیان فروش دارایی ثابت) ...")
    accounts = ledger.ensure_chart_of_accounts()
    print(f"✅ {len(accounts)} حساب در کدینگ حساب‌ها آماده است.")

    print("🎉 مهاجرت کامل شد. حالا می‌توانید استهلاک و فروش/اسقاط دارایی‌های ثابت را ثبت کنید.")
