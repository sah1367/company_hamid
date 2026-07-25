# migrate_gl_opening_balances.py
# رفع کمبود شماره ۱ بررسی بین‌المللی (۲۰۲۶-۰۷-۲۲): تا امروز، ترازنامه از زیردفترهای
# قدیمی (Customer/Vendor/Borrower + مسیرهایی مثل VendorPayment/CustomerPayment/
# CustomerTransfer/CustomerCurrencyExchange که هیچ‌کدام سند دفتر کل نمی‌ساختند)
# محاسبه می‌شد، نه از دفتر کل. حالا که balance_sheet_summary() از حساب‌های ۱۲۰۰/۲۱۰۰/۱۴۵۰
# دفتر کل تغذیه می‌شود، این اسکریپت یک‌بار مانده‌ی واقعی هر مشتری/فروشنده/قرضه را با
# مانده‌ی فعلی دفتر کل مقایسه می‌کند و مابه‌التفاوت را (اگر بود) با یک سند شفاف به حساب
# «۳۹۵۰ تعدیل افتتاحیه» می‌بندد — به‌جای این‌که در یک رقم موازنه‌کننده گم شود.
#
# ایمن برای اجرای مکرر (idempotent): هر بار قبل از محاسبه، سند تعدیل قبلیِ همان
# طرف‌حساب را پاک و دوباره با مبلغ تازه می‌سازد — پس با هر پیشرفت آینده (مثلاً وقتی
# COGS/انبار هم به دفتر کل وصل شود)، اجرای دوباره این اسکریپت خودش را با وضعیت تازه
# هماهنگ می‌کند.
#
# توجه مهم: کارمندان (employee) و مسیر قدیمی VendorPayment (که اصلاً فیلد بانک ندارد)
# در این تعدیل دخیل نیستند —
#   - کارمندان: طبق طراحی موجود (مبنای نقدی ساده)، اصلاً حساب دریافتنی/پرداختنی جداگانه‌ای
#     در دفتر کل ندارند (مستقیماً به هزینه معاش ۶۰۰۰ می‌روند)، پس چیزی برای تطبیق نیست.
#   - VendorPayment: چون هرگز مشخص نبوده پرداخت از کدام بانک انجام شده، اثر آن در
#     مانده‌ی زیردفتر فروشنده (vendor_balance) لحاظ می‌شود و بخشی از مابه‌التفاوت همین
#     تعدیل را تشکیل می‌دهد — نه یک سند جداگانه به نام خودش.
#
# اجرا: python migrate_gl_opening_balances.py

from app import create_app, db
from app import ledger
from app.models import Customer, Vendor, Borrower, JournalEntryLine

app = create_app()


def _gl_party_balance_usd(account, party_type, party_id):
    """مانده‌ی یک طرف‌حساب مشخص در یک حساب کنترلی دفتر کل (فقط سطرهایی که party_type/party_id این طرف را دارند)."""
    debit = db.session.query(db.func.coalesce(db.func.sum(JournalEntryLine.amount_usd), 0.0)).filter(
        JournalEntryLine.account_id == account.id,
        JournalEntryLine.party_type == party_type,
        JournalEntryLine.party_id == party_id,
        JournalEntryLine.is_debit == True).scalar() or 0.0
    credit = db.session.query(db.func.coalesce(db.func.sum(JournalEntryLine.amount_usd), 0.0)).filter(
        JournalEntryLine.account_id == account.id,
        JournalEntryLine.party_type == party_type,
        JournalEntryLine.party_id == party_id,
        JournalEntryLine.is_debit == False).scalar() or 0.0
    if account.normal_balance == 'debit':
        return debit - credit
    return credit - debit


with app.app_context():
    from app.routes import (customer_balance_by_currency, vendor_balance_by_currency,
                             borrower_balance_by_currency, amount_to_usd)

    print("در حال آماده‌سازی کدینگ حساب‌ها (افزودن ۳۹۵۰ در صورت نبود) ...")
    ledger.ensure_chart_of_accounts()

    ar_acc = ledger.get_account('1200')
    ap_acc = ledger.get_account('2100')
    borrower_acc = ledger.get_account('1450')

    n_adjusted = 0

    print("در حال تطبیق مشتریان با حساب ۱۲۰۰ ...")
    for c in Customer.query.all():
        ledger.reverse_journal_entries('gl_opening_customer', c.id)
        db.session.flush()
        # توجه: customer_balance_by_currency منفی=بدهکار برمی‌گرداند؛ برای هم‌جهت‌شدن با
        # ۱۲۰۰ (بدهکار طبیعی = دریافتنی)، علامت را مثل balance_sheet_summary برعکس می‌کنیم.
        legacy_usd = sum(-amount_to_usd(amt, cid) for cid, amt in customer_balance_by_currency(c.id).items())
        gl_usd = _gl_party_balance_usd(ar_acc, 'customer', c.id)
        diff = round(legacy_usd - gl_usd, 2)
        if abs(diff) >= 0.01:
            n_adjusted += 1
        ledger.post_gl_opening_adjustment('customer', c.id, c.name, '1200', diff)
        db.session.commit()

    print("در حال تطبیق فروشندگان با حساب ۲۱۰۰ ...")
    for v in Vendor.query.all():
        ledger.reverse_journal_entries('gl_opening_vendor', v.id)
        db.session.flush()
        legacy_usd = sum(amount_to_usd(amt, cid) for cid, amt in vendor_balance_by_currency(v.id).items())
        gl_usd = _gl_party_balance_usd(ap_acc, 'vendor', v.id)
        diff = round(legacy_usd - gl_usd, 2)
        if abs(diff) >= 0.01:
            n_adjusted += 1
        ledger.post_gl_opening_adjustment('vendor', v.id, v.name, '2100', diff)
        db.session.commit()

    print("در حال تطبیق قرضه‌ها با حساب ۱۴۵۰ ...")
    for b in Borrower.query.all():
        ledger.reverse_journal_entries('gl_opening_borrower', b.id)
        db.session.flush()
        # borrower_balance_by_currency: مثبت = ما بدهکاریم (پرداختنی)، منفی = او بدهکار است (دریافتنی).
        # ۱۴۵۰ بدهکار-طبیعی (دارایی/دریافتنی) تعریف شده، پس علامت را برعکس می‌کنیم.
        legacy_usd = sum(-amount_to_usd(amt, cid) for cid, amt in borrower_balance_by_currency(b.id).items())
        gl_usd = _gl_party_balance_usd(borrower_acc, 'borrower', b.id)
        diff = round(legacy_usd - gl_usd, 2)
        if abs(diff) >= 0.01:
            n_adjusted += 1
        ledger.post_gl_opening_adjustment('borrower', b.id, b.name, '1450', diff)
        db.session.commit()

    print(f"✅ تمام شد. {n_adjusted} طرف‌حساب نیاز به سند تعدیل داشتند (حساب ۳۹۵۰).")
    print("اکنون balance_sheet_summary() از دفتر کل تغذیه می‌شود و دریافتنی/پرداختنی/قرضه آن")
    print("با زیردفترهای قدیمی هم‌تراز است. مابه‌التفاوت باقی‌مانده در equity_variance فقط")
    print("باید از کمبودهای شناخته‌شدهٔ دیگر باشد (انبار/COGS هنوز به دفتر کل وصل نیست).")
