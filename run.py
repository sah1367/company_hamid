import os
from app import create_app

app = create_app()

if __name__ == "__main__":
    # debug فقط وقتی True می‌شود که صراحتا در .env با FLASK_DEBUG=1 فعال شده باشد.
    # در تولید (Railway/Heroku/…) gunicorn این فایل را اجرا نمی‌کند و این بلاک
    # اصلا فراخوانی نمی‌شود؛ اما برای اطمینان دوباره هم اینجا چک شده.
    debug_mode = os.environ.get('FLASK_DEBUG', '0') == '1'
    port = int(os.environ.get('PORT', 5080))
    app.run(debug=debug_mode, port=port)