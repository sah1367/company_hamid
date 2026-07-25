# ==========================================
# قفل دورهٔ مالی + ردگیری تغییرات (Audit Trail) — به‌صورت خودکار و سراسری
# ==========================================
# این فایل با یک شنوندهٔ سطح‌پایین SQLAlchemy (before_flush) کار می‌کند که روی
# «هر» commit در کل برنامه اجرا می‌شود — نه فقط در چند روت خاص. یعنی حتی اگر
# فردا یک روت جدید نوشته شود، نیازی به اضافه کردن دستی قفل/لاگ در آن نیست.
#
# دو کار انجام می‌شود:
#   ۱) قفل دوره: اگر رکوردی که حذف یا ویرایش می‌شود، یک فیلد «date» با تاریخی
#      «تا و شامل» تاریخ قفل فعلی داشته باشد، عملیات با خطا متوقف می‌شود.
#   ۲) ثبت لاگ: برای هر حذف/ویرایش، یک ردیف AuditLog با عکس کامل رکورد «درست
#      قبل از» تغییر ثبت می‌شود — حتی اگر بعداً واقعاً حذف شود، اثرش می‌ماند.
import json
from datetime import date as date_cls, datetime
from decimal import Decimal

from flask import session as flask_session
from sqlalchemy import event
from sqlalchemy.orm import Session

from . import db

# جدول‌هایی که خودشان بخشی از زیرساخت لاگ/قفل هستند — نباید روی خودشان لاگ گرفت
# (وگرنه هر تغییر یک لاگ جدید می‌سازد که آن هم یک تغییر است و...)
_EXEMPT_TABLES = {'audit_log', 'period_lock'}
_listeners_registered = False


class PeriodLockedError(Exception):
    """وقتی کاربر بخواهد رکورد یک دورهٔ بسته‌شده را ویرایش/حذف کند، این خطا داده می‌شود."""
    def __init__(self, table_name, record_date, locked_through):
        self.table_name = table_name
        self.record_date = record_date
        self.locked_through = locked_through
        super().__init__(
            f'رکورد {table_name} با تاریخ {record_date} در دورهٔ قفل‌شده (تا {locked_through}) است')


def get_active_lock():
    """جدیدترین ردیف PeriodLock را برمی‌گرداند (یا None اگر هیچ دوره‌ای قفل نشده)."""
    from .models import PeriodLock
    return PeriodLock.query.order_by(PeriodLock.id.desc()).first()


def _get_record_date(obj):
    d = getattr(obj, 'date', None)
    return d if isinstance(d, date_cls) else None


def model_to_dict(obj):
    """یک شیء مدل را به دیکشنری قابل ذخیره در JSON تبدیل می‌کند."""
    result = {}
    for col in obj.__table__.columns:
        try:
            val = getattr(obj, col.name)
        except Exception:
            continue
        if isinstance(val, (date_cls, datetime)):
            val = val.isoformat()
        elif isinstance(val, Decimal):
            val = float(val)
        result[col.name] = val
    return result


def _current_username():
    try:
        return flask_session.get('username')
    except Exception:
        return None


def register_audit_listeners():
    """یک‌بار در create_app() صدا زده می‌شود تا شنونده‌ها فعال شوند."""
    global _listeners_registered
    if _listeners_registered:
        return
    _listeners_registered = True

    @event.listens_for(Session, 'before_flush')
    def _before_flush(session, flush_context, instances):
        locked_through = None
        lock_checked = False

        def get_lock():
            nonlocal locked_through, lock_checked
            if not lock_checked:
                active = get_active_lock()
                locked_through = active.locked_through if active else None
                lock_checked = True
            return locked_through

        from .models import AuditLog  # وارد کردن دیرهنگام برای جلوگیری از حلقهٔ ایمپورت

        for obj in list(session.deleted):
            table_name = getattr(obj, '__tablename__', None)
            if not table_name or table_name in _EXEMPT_TABLES:
                continue

            record_date = _get_record_date(obj)
            if record_date is not None:
                lt = get_lock()
                if lt and record_date <= lt:
                    raise PeriodLockedError(table_name, record_date, lt)

            session.add(AuditLog(
                table_name=table_name, record_id=getattr(obj, 'id', None), action='delete',
                snapshot_json=json.dumps(model_to_dict(obj), ensure_ascii=False),
                username=_current_username(),
            ))

        for obj in list(session.dirty):
            table_name = getattr(obj, '__tablename__', None)
            if not table_name or table_name in _EXEMPT_TABLES:
                continue
            if not session.is_modified(obj, include_collections=False):
                continue

            record_date = _get_record_date(obj)
            if record_date is not None:
                lt = get_lock()
                if lt and record_date <= lt:
                    raise PeriodLockedError(table_name, record_date, lt)

            # عکس «قبل از تغییر» را از تاریخچهٔ SQLAlchemy می‌گیریم، نه از خود obj
            # (چون obj همین الان مقادیر جدید را دارد)
            before = {}
            for col in obj.__table__.columns:
                hist = db.inspect(obj).attrs[col.name].history
                if hist.deleted:
                    old_val = hist.deleted[0]
                    if isinstance(old_val, (date_cls, datetime)):
                        old_val = old_val.isoformat()
                    elif isinstance(old_val, Decimal):
                        old_val = float(old_val)
                    before[col.name] = old_val
            if not before:
                continue  # چیزی واقعاً تغییر نکرده (فقط relationship لود شده بود)

            session.add(AuditLog(
                table_name=table_name, record_id=getattr(obj, 'id', None), action='update',
                snapshot_json=json.dumps(before, ensure_ascii=False),
                username=_current_username(),
            ))
