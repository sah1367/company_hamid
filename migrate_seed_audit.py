# migrate_seed_audit.py
# این اسکریپت را یک‌بار بعد از آپدیت کد اجرا کنید تا جدول‌های جدید
# (audit_log, period_lock) در دیتابیس ساخته شوند.
# اجرا: python migrate_seed_audit.py

from app import create_app, db

app = create_app()

with app.app_context():
    print("در حال ساخت جدول‌های قفل دوره / ردگیری تغییرات (در صورت نبود) ...")
    db.create_all()
    print("✅ آماده است. از منوی «صفحه مدیریت» وارد «ردگیری تغییرات» یا «قفل دوره مالی» شوید.")
