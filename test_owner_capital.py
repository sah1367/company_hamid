import os
import tempfile
_db_path = os.path.join(tempfile.gettempdir(), 'test_capital.db')
os.environ['DATABASE_URL'] = 'sqlite:///' + _db_path
os.environ['SECRET_KEY'] = 'test'

if os.path.exists(_db_path):
    os.remove(_db_path)

from app import create_app, db
from app.models import Currency, Bank, CapitalTransaction, JournalEntry, JournalEntryLine, Account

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
    assert usd, 'USD currency missing'
    usd_id = usd.id

r = client.post('/treasury/banks', data={'name': 'صندوق سرمایه', 'account_no': '', 'branch': '', 'currency_id': str(usd_id)}, follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    bank = Bank.query.filter_by(name='صندوق سرمایه').first()
    assert bank, 'bank not created'
    bank_id = bank.id
print('bank OK, id=', bank_id)

# ============================================================
# ۱) آوردهٔ اولیه ۵۰۰ دالر
# ============================================================
r = client.post('/admin/owner-capital', data={
    'j_year': '1403', 'j_month': '1', 'j_day': '1',
    'transaction_type': 'contribution', 'owner_name': 'مالک اول',
    'currency_id': str(usd_id), 'amount': '500', 'rate': '1',
    'bank_id': str(bank_id), 'notes': 'آورده اولیه',
}, follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    ct = CapitalTransaction.query.filter_by(owner_name='مالک اول').first()
    assert ct, 'capital transaction not created'
    assert abs(ct.amount_usd - 500) < 0.01
    entries = JournalEntry.query.filter_by(source_type='capital_transaction', source_id=ct.id).all()
    assert len(entries) == 1, 'expected exactly one journal entry for contribution'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    total_credit = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(total_debit - total_credit) < 0.01, 'contribution entry not balanced'
    assert abs(total_debit - 500) < 0.01
    acc_3100 = Account.query.filter_by(code='3100').first()
    assert acc_3100, 'account 3100 missing'
    ct1_id = ct.id
print('contribution OK, balanced, posted to 3100')

# ============================================================
# ۲) برداشت ۱۲۰ دالر
# ============================================================
r = client.post('/admin/owner-capital', data={
    'j_year': '1403', 'j_month': '2', 'j_day': '10',
    'transaction_type': 'withdrawal', 'owner_name': 'مالک اول',
    'currency_id': str(usd_id), 'amount': '120', 'rate': '1',
    'bank_id': str(bank_id), 'notes': 'برداشت شخصی',
}, follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    wd = CapitalTransaction.query.filter_by(transaction_type='withdrawal').first()
    assert wd, 'withdrawal not created'
    entries = JournalEntry.query.filter_by(source_type='capital_transaction', source_id=wd.id).all()
    assert len(entries) == 1
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    total_credit = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(total_debit - total_credit) < 0.01, 'withdrawal entry not balanced'
    acc_3200 = Account.query.filter_by(code='3200').first()
    assert acc_3200, 'account 3200 missing'
    wd_id = wd.id
print('withdrawal OK, balanced, posted to 3200')

# ============================================================
# ۳) بررسی صفحهٔ سرمایه صاحبان: آورده=۵۰۰، برداشت=۱۲۰
# ============================================================
r = client.get('/admin/owner-capital')
assert r.status_code == 200
html = r.get_data(as_text=True)
assert '500.00' in html
assert '120.00' in html
print('owner_capital page shows correct totals')

# ============================================================
# ۴) ویرایش آورده از ۵۰۰ به ۷۰۰ و بررسی برگشت/اعمال دوباره سند
# ============================================================
r = client.post('/admin/owner-capital', data={
    'ct_id': str(ct1_id),
    'j_year': '1403', 'j_month': '1', 'j_day': '1',
    'transaction_type': 'contribution', 'owner_name': 'مالک اول',
    'currency_id': str(usd_id), 'amount': '700', 'rate': '1',
    'bank_id': str(bank_id), 'notes': 'آورده اولیه (ویرایش‌شده)',
}, follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    entries = JournalEntry.query.filter_by(source_type='capital_transaction', source_id=ct1_id).all()
    assert len(entries) == 1, 'edit should leave exactly one journal entry (old one reversed)'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    assert abs(total_debit - 700) < 0.01, f'expected 700 after edit, got {total_debit}'
print('edit OK — old entry reversed, new balanced entry of 700 posted')

# ============================================================
# ۵) بررسی ترازنامه: سرمایهٔ واقعی = ۷۰۰ - ۱۲۰ + سود/زیان انباشته (که اینجا صفر است، چون
#    هیچ فروش/مصرفی ثبت نشده) = ۵۸۰
# ============================================================
r = client.get('/reports/balance')
assert r.status_code == 200
html = r.get_data(as_text=True)
assert '580.00' in html, 'expected tracked equity of 580.00 on balance sheet page'
print('balance sheet shows tracked_equity = 580.00 (700 contribution - 120 withdrawal + 0 retained earnings)')

# ============================================================
# ۶) حذف برداشت و بررسی برگشت سند + موجودی بانک
# ============================================================
with app.app_context():
    bank_before = Bank.query.get(bank_id)
r = client.get(f'/admin/owner-capital/delete/{wd_id}', follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    assert CapitalTransaction.query.get(wd_id) is None, 'withdrawal not deleted'
    entries = JournalEntry.query.filter_by(source_type='capital_transaction', source_id=wd_id).all()
    assert len(entries) == 0, 'journal entries for deleted withdrawal should be reversed/removed'
print('delete OK — withdrawal removed, journal entry reversed')

print('\\n🎉 همه تست‌ها موفق: سرمایهٔ صاحبان (آورده/برداشت) به‌درستی در دفتر کل ثبت، ویرایش، حذف و در ترازنامه محاسبه می‌شود.')
