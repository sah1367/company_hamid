import os
import secrets
import warnings
from dotenv import load_dotenv

basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(basedir, '.env'))


def _build_secret_key():
    """کلید امنیتی برنامه را از متغیر محیطی می‌خواند.
    اگر تنظیم نشده باشد، یک کلید تصادفی موقت می‌سازد (فقط برای توسعه محلی)
    و هشدار می‌دهد — چون بدون SECRET_KEY ثابت، سشن کاربران با هر ری‌استارت
    باطل می‌شود و در تولید هرگز نباید این حالت رخ دهد."""
    key = os.environ.get('SECRET_KEY')
    if key:
        return key
    warnings.warn(
        "⚠️  SECRET_KEY در متغیر محیطی تنظیم نشده است. یک کلید موقت تصادفی "
        "ساخته شد که با هر ری‌استارت برنامه عوض می‌شود. این حالت فقط برای "
        "توسعه محلی قابل قبول است — پیش از انتشار در تولید، SECRET_KEY را "
        "در فایل .env تنظیم کنید (به .env.example نگاه کنید).",
        RuntimeWarning,
    )
    return secrets.token_hex(32)


def _build_database_uri():
    """از متغیر محیطی DATABASE_URL استفاده می‌کند (برای Railway/Heroku و غیره)،
    در غیر این صورت به آدرس محلی PostgreSQL پیش‌فرض برمی‌گردد."""
    uri = os.environ.get('DATABASE_URL')
    if uri:
        # برخی سرویس‌ها postgres:// می‌دهند که SQLAlchemy جدید آن را قبول نمی‌کند
        if uri.startswith('postgres://'):
            uri = uri.replace('postgres://', 'postgresql://', 1)
        return uri

    return 'postgresql://postgres:Admin1234@localhost:5432/international_acaunting'


class Config:
    SECRET_KEY = _build_secret_key()

    SQLALCHEMY_DATABASE_URI = _build_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True,
        'pool_recycle': 280,
    }

    # ===== امنیت جلسه (Session) =====
    SESSION_COOKIE_HTTPONLY = True          # جاوااسکریپت نمی‌تواند کوکی سشن را بخواند
    SESSION_COOKIE_SAMESITE = 'Lax'         # محافظت پایه در برابر CSRF
    SESSION_COOKIE_SECURE = os.environ.get('FLASK_ENV') == 'production'  # فقط HTTPS در تولید
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8  # ۸ ساعت بی‌فعالیتی = خروج خودکار

    # ===== تنظیمات محیط اجرا =====
    DEBUG = os.environ.get('FLASK_DEBUG', '0') == '1'
