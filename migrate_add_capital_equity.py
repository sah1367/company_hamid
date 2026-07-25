# migrate_add_capital_equity.py
# این اسکریپت را یک بار بعد از آپدیت کد اجرا کنید تا:
#   ۱) جدول جدید capital_transaction (آورده/برداشت صاحبان سرمایه) ساخته شود
#   ۲) حساب جدید «۳۲۰۰ برداشت صاحبان سرمایه» به کدینگ حساب‌ها اضافه شود
#      (حساب ۳۱۰۰ آورده صاحبان سرمایه از قبل موجود بود)
#
# اجرا: python migrate_add_capital_equity.py
#
# نکته: این اسکریپت idempotent است — اگر دوباره اجرا شود، جدول/حساب موجود را
# نادیده می‌گیرد و خطا نمی‌دهد.

from app import create_app, db
from app import ledger
from app import models  # noqa: F401  (برای اطمینان از بارگذاری همه مدل‌ها در metadata)

app = create_app()

with app.app_context():
    print("در حال ساخت جدول capital_transaction (در صورت نبود) ...")
    db.create_all()
    print("در حال بروزرسانی کدینگ حساب‌ها (افزودن ۳۲۰۰ در صورت نبود) ...")
    accounts = ledger.ensure_chart_of_accounts()
    print(f"✅ {len(accounts)} حساب در کدینگ پایه آماده است.")
    print("🎉 اکنون از منوی «صفحه مدیریت» → «سرمایه صاحبان (آورده/برداشت)» قابل استفاده است.")
