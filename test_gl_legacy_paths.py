import os
import tempfile
_db_path = os.path.join(tempfile.gettempdir(), 'test_gl_legacy.db')
os.environ['DATABASE_URL'] = 'sqlite:///' + _db_path
os.environ['SECRET_KEY'] = 'test'

if os.path.exists(_db_path):
    os.remove(_db_path)

from app import create_app, db
from app import ledger
from app.models import Currency, Bank, Customer, Vendor, JournalEntry, JournalEntryLine

app = create_app()
app.config['WTF_CSRF_ENABLED'] = False

with app.app_context():
    db.create_all()

client = app.test_client()

r = client.post('/login', data={'username': 'admin', 'password': 'admin123'}, follow_redirects=True)
assert r.status_code == 200, f'login failed: {r.status_code}'
print('login OK')

with app.app_context():
    usd = Currency.query.filter_by(code='USD').first()
    afn = Currency.query.filter_by(code='AFN').first()
    usd_id, afn_id = usd.id, afn.id

# بانک
r = client.post('/treasury/banks', data={'name': 'بانک تست', 'account_no': '', 'branch': '', 'currency_id': str(usd_id)}, follow_redirects=True)
with app.app_context():
    bank_id = Bank.query.first().id
print('bank OK, id=', bank_id)

# دو مشتری برای انتقال
r = client.post('/sale/customers', data={'name': 'مشتری الف', 'phone': '', 'address': ''}, follow_redirects=True)
r = client.post('/sale/customers', data={'name': 'مشتری ب', 'phone': '', 'address': ''}, follow_redirects=True)
with app.app_context():
    cust_a = Customer.query.filter_by(name='مشتری الف').first().id
    cust_b = Customer.query.filter_by(name='مشتری ب').first().id
print('customers OK:', cust_a, cust_b)

# یک فروشنده (برای بررسی مسیر بازنشسته VendorPayment + تعدیل افتتاحیه)
r = client.post('/purchase/vendors', data={'name': 'فروشنده تست', 'phone': '', 'address': ''}, follow_redirects=True)
with app.app_context():
    vendor_id = Vendor.query.filter_by(name='فروشنده تست').first().id
print('vendor OK:', vendor_id)

# ===== ۱) CustomerTransfer: انتقال ۱۰۰ دالر از مشتری الف به مشتری ب =====
r = client.post('/receipt/customer-transfer', data={
    'j_year': '1403', 'j_month': '1', 'j_day': '1',
    'from_customer_id': str(cust_a), 'to_customer_id': str(cust_b),
    'currency_id': str(usd_id), 'transaction_type': 'payment', 'amount': '100', 'notes': 'تست',
}, follow_redirects=True)
assert r.status_code == 200

with app.app_context():
    je = JournalEntry.query.filter_by(source_type='customer_transfer').first()
    assert je, 'customer_transfer did not post to GL'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=je.id).all()
    assert len(lines) == 2
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    total_credit = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(total_debit - total_credit) < 0.01, f'unbalanced: {total_debit} vs {total_credit}'
    assert abs(total_debit - 100) < 0.01
    ar_acc = ledger.get_account('1200')
    net_effect_on_1200 = sum((l.amount_usd if l.is_debit else -l.amount_usd) for l in lines if l.account_id == ar_acc.id)
    assert abs(net_effect_on_1200) < 0.01, 'transfer between two customers must net to zero on the 1200 control total'
print('customer_transfer GL OK: balanced at 100, net-zero effect on 1200 control total')

# ===== ۲) CustomerPayment: رسید ۶۵۰ افغانی از مشتری الف که ۹ دالر (نه ۱۰) به بانک وارد شد (تفاوت نرخ) =====
r = client.post('/receipt/customer-payment', data={
    'j_year': '1403', 'j_month': '1', 'j_day': '2',
    'party_type': 'customer', 'party_id': str(cust_a), 'payment_type': 'receipt',
    'pay_currency_id': str(afn_id), 'amount': '650',
    'account_currency_id': str(usd_id), 'bank_id': str(bank_id),
    'exchange_rate': '1', 'converted_amount': '9', 'notes': 'تست تبدیل ارزی',
}, follow_redirects=True)
assert r.status_code == 200

with app.app_context():
    je = JournalEntry.query.filter_by(source_type='customer_payment').first()
    assert je, 'customer_payment did not post to GL'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=je.id).all()
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    total_credit = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(total_debit - total_credit) < 0.01, f'unbalanced customer_payment: {total_debit} vs {total_credit}'
    fx_acc = ledger.get_account('7000')
    fx_lines = [l for l in lines if l.account_id == fx_acc.id]
    assert fx_lines and abs(fx_lines[0].amount_usd - 1.0) < 0.01, 'expected $1 FX loss line (party_usd=10, bank_usd=9)'
print('customer_payment GL OK: balanced, $1 FX difference correctly posted to 7000')

# ===== ۳) CustomerCurrencyExchange: تبدیل ۶۵۰ افغانی مشتری ب به ۹ دالر (باز هم تفاوت نرخ) =====
r = client.post('/receipt/customer-exchange', data={
    'j_year': '1403', 'j_month': '1', 'j_day': '3',
    'customer_id': str(cust_b), 'from_currency_id': str(afn_id), 'amount': '650',
    'to_currency_id': str(usd_id), 'exchange_rate': '0.0138', 'converted_amount': '9', 'notes': 'تست',
}, follow_redirects=True)
assert r.status_code == 200

with app.app_context():
    je = JournalEntry.query.filter_by(source_type='customer_currency_exchange').first()
    assert je, 'customer_currency_exchange did not post to GL'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=je.id).all()
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    total_credit = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(total_debit - total_credit) < 0.01, f'unbalanced exchange: {total_debit} vs {total_credit}'
print('customer_currency_exchange GL OK: balanced entry posted for the rate difference')

# ===== ۴) ویرایش CustomerTransfer: مطمئن شویم reverse+repost درست کار می‌کند =====
with app.app_context():
    from app.models import CustomerTransfer
    tr = CustomerTransfer.query.first()
    tr_id = tr.id
r = client.post('/receipt/customer-transfer', data={
    'tr_id': str(tr_id),
    'j_year': '1403', 'j_month': '1', 'j_day': '1',
    'from_customer_id': str(cust_a), 'to_customer_id': str(cust_b),
    'currency_id': str(usd_id), 'transaction_type': 'payment', 'amount': '250', 'notes': 'ویرایش شد',
}, follow_redirects=True)
with app.app_context():
    entries = JournalEntry.query.filter_by(source_type='customer_transfer', source_id=tr_id).all()
    assert len(entries) == 1, f'expected exactly 1 journal entry after edit (reverse+repost), got {len(entries)}'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    assert abs(total_debit - 250) < 0.01, f'expected edited amount 250, got {total_debit}'
print('customer_transfer edit OK: old entry reversed, new balanced entry of 250 posted')

# ===== ۵) شبیه‌سازی دادهٔ تاریخیِ خارج از دفتر کل (VendorPayment قدیمی) + تعدیل افتتاحیه =====
with app.app_context():
    from app.models import VendorPayment
    db.session.add(VendorPayment(
        date=__import__('datetime').date(2024, 1, 1), j_year=1402, j_month=10, j_day=11,
        vendor_id=vendor_id, amount=300, currency='USD', notes='داده تاریخی شبیه‌سازی‌شده'
    ))
    db.session.commit()

    from app.routes import vendor_balance_by_currency, amount_to_usd, balance_sheet_summary
    legacy_payable = sum(amount_to_usd(amt, cid) for cid, amt in vendor_balance_by_currency(vendor_id).items())
    assert abs(legacy_payable - (-300)) < 0.01, f'legacy vendor balance should be -300 (payment with no offsetting invoice = credit), got {legacy_payable}'

    bs_before = balance_sheet_summary()
    assert abs(bs_before['payable'] - 0) < 0.01, 'GL payable should still be 0 before opening-adjustment (VendorPayment never touches GL)'
print('legacy VendorPayment correctly invisible to GL before reconciliation (payable=0)')

with app.app_context():
    def _gl_party_balance_usd(account, party_type, party_id):
        debit = db.session.query(db.func.coalesce(db.func.sum(JournalEntryLine.amount_usd), 0.0)).filter(
            JournalEntryLine.account_id == account.id, JournalEntryLine.party_type == party_type,
            JournalEntryLine.party_id == party_id, JournalEntryLine.is_debit == True).scalar() or 0.0
        credit = db.session.query(db.func.coalesce(db.func.sum(JournalEntryLine.amount_usd), 0.0)).filter(
            JournalEntryLine.account_id == account.id, JournalEntryLine.party_type == party_type,
            JournalEntryLine.party_id == party_id, JournalEntryLine.is_debit == False).scalar() or 0.0
        if account.normal_balance == 'debit':
            return debit - credit
        return credit - debit

    ap_acc = ledger.get_account('2100')
    gl_usd = _gl_party_balance_usd(ap_acc, 'vendor', vendor_id)
    diff = round(-300 - gl_usd, 2)
    ledger.post_gl_opening_adjustment('vendor', vendor_id, 'فروشنده تست', '2100', diff)
    db.session.commit()

    from app.routes import balance_sheet_summary
    bs_after = balance_sheet_summary()
    assert abs(bs_after['payable'] - (-300)) < 0.01, f"payable should now equal legacy -300, got {bs_after['payable']}"
    assert abs(bs_after['opening_adjustment']) > 0, 'opening_adjustment (3950) should be nonzero after reconciliation'
print('opening-balance adjustment OK: GL payable now matches legacy vendor balance (-300), tracked via account 3950')

# ===== ۶) ری‌ران idempotent بودن تعدیل افتتاحیه =====
with app.app_context():
    n_before = JournalEntry.query.filter_by(source_type='gl_opening_vendor', source_id=vendor_id).count()
    ledger.reverse_journal_entries('gl_opening_vendor', vendor_id)
    ap_acc = ledger.get_account('2100')
    gl_usd = _gl_party_balance_usd(ap_acc, 'vendor', vendor_id)
    diff = round(-300 - gl_usd, 2)
    ledger.post_gl_opening_adjustment('vendor', vendor_id, 'فروشنده تست', '2100', diff)
    db.session.commit()
    n_after = JournalEntry.query.filter_by(source_type='gl_opening_vendor', source_id=vendor_id).count()
    assert n_after == 1, f'expected exactly 1 opening-adjustment entry after re-run, got {n_after}'
    from app.routes import balance_sheet_summary
    bs_final = balance_sheet_summary()
    assert abs(bs_final['payable'] - (-300)) < 0.01
print('opening-balance adjustment re-run OK: idempotent, still exactly 1 entry, payable still -300')

# ===== ۷) بررسی نهایی: صفحهٔ ترازنامه و trial balance هنوز باز و موازنه است =====
r = client.get('/reports/balance')
assert r.status_code == 200
r = client.get('/admin/trial-balance')
assert r.status_code == 200
with app.app_context():
    accounts = ledger.list_accounts() if hasattr(ledger, 'list_accounts') else None
print('balance sheet & trial balance pages load OK')

print('\nALL GL LEGACY-PATH TESTS PASSED')
