import os
import tempfile
_db_path = os.path.join(tempfile.gettempdir(), 'test_audit.db')
os.environ['DATABASE_URL'] = 'sqlite:///' + _db_path
os.environ['SECRET_KEY'] = 'test'
if os.path.exists(_db_path):
    os.remove(_db_path)

from app import create_app, db
from app.models import Currency, Bank, Customer, CashTransaction, AuditLog, PeriodLock

app = create_app()
app.config['WTF_CSRF_ENABLED'] = False

with app.app_context():
    db.create_all()

client = app.test_client()
client.post('/login', data={'username': 'admin', 'password': 'admin123'})

with app.app_context():
    usd_id = Currency.query.filter_by(code='USD').first().id

client.post('/treasury/banks', data={'name': 'b', 'account_no': '', 'branch': '', 'currency_id': str(usd_id)})
with app.app_context():
    bank_id = Bank.query.first().id

client.post('/sale/customers', data={'name': 'c', 'address': '', 'book_no': '', 'phone': '', 'category_id': ''})
with app.app_context():
    cust_id = Customer.query.first().id

# ==========================================
# ۱) تست ردگیری تغییرات: ثبت، ویرایش، حذف — هر کدام باید لاگ بسازند
# ==========================================
print('--- audit log tests ---')

r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '1',
    'party_type': 'customer', 'party_id': str(cust_id),
    'currency_id': str(usd_id), 'transaction_type': 'receipt',
    'bank_id': str(bank_id), 'amount': '100', 'check_no': '', 'notes': 'اول',
})
with app.app_context():
    ct_id = CashTransaction.query.first().id
    assert AuditLog.query.count() == 0, 'create نباید لاگ بسازد (فقط update/delete)'
print('create: no audit log OK (as intended)')

r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '1',
    'party_type': 'customer', 'party_id': str(cust_id),
    'currency_id': str(usd_id), 'transaction_type': 'receipt',
    'bank_id': str(bank_id), 'amount': '75', 'check_no': '', 'notes': 'دوم',
    'ct_id': str(ct_id),
})
with app.app_context():
    logs = AuditLog.query.filter_by(table_name='cash_transaction', action='update').all()
    assert len(logs) == 1, f'expected 1 update log, got {len(logs)}'
    import json as _json
    snap = _json.loads(logs[0].snapshot_json)
    assert snap['amount'] == 100, f"snapshot should hold OLD amount (100), got {snap['amount']}"
    assert snap['notes'] == 'اول', f"snapshot should hold OLD notes, got {snap['notes']}"
    assert logs[0].username == 'admin'
    print('edit: audit log OK — captured old amount (100) and old notes correctly')

r = client.get(f'/receipt/cash-transaction/delete/{ct_id}')
with app.app_context():
    logs = AuditLog.query.filter_by(table_name='cash_transaction', action='delete').all()
    assert len(logs) == 1, f'expected 1 delete log, got {len(logs)}'
    snap = _json.loads(logs[0].snapshot_json)
    assert snap['amount'] == 75, f"snapshot should hold amount at time of delete (75), got {snap['amount']}"
    print('delete: audit log OK — captured pre-delete amount (75)')

# ==========================================
# ۲) تست قفل دورهٔ مالی: قفل تا ۱۴۰۳/۵/۱۵ — تراکنش تاریخ ۱۴۰۳/۵/۱ نباید قابل حذف/ویرایش باشد
# ==========================================
print('\n--- period lock tests ---')

r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '1',
    'party_type': 'customer', 'party_id': str(cust_id),
    'currency_id': str(usd_id), 'transaction_type': 'receipt',
    'bank_id': str(bank_id), 'amount': '200', 'check_no': '', 'notes': 'قدیمی',
})
with app.app_context():
    old_ct = CashTransaction.query.filter_by(notes='قدیمی').first()
    old_ct_id = old_ct.id

# قفل کردن دوره تا ۱۴۰۳/۵/۱۵ (بعد از تاریخ تراکنش بالا)
r = client.post('/admin/period-lock', data={'j_year': '1403', 'j_month': '5', 'j_day': '15', 'note': 'تست قفل'})
with app.app_context():
    lock = PeriodLock.query.order_by(PeriodLock.id.desc()).first()
    assert lock is not None
    print('period lock created, locked_through =', lock.locked_through)

# تلاش برای حذف تراکنش قدیمی (تاریخش قبل از قفل است) — باید رد شود
r = client.get(f'/receipt/cash-transaction/delete/{old_ct_id}', follow_redirects=True)
with app.app_context():
    still_exists = CashTransaction.query.get(old_ct_id)
    assert still_exists is not None, 'رکورد قفل‌شده نباید حذف شود، اما حذف شد!'
    print('locked-period delete correctly BLOCKED — record still exists')

body = r.get_data(as_text=True)
import re
flashes = re.findall(r'alert alert-\w+">(.*?)</div>', body)
assert any('دورهٔ مالی بسته' in f for f in flashes), f'expected lock-related flash, got: {flashes}'
print('lock flash message shown correctly')

# تلاش برای حذف یک تراکنش با تاریخ بعد از قفل (۱۴۰۳/۵/۲۰) — باید موفق شود
r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '20',
    'party_type': 'customer', 'party_id': str(cust_id),
    'currency_id': str(usd_id), 'transaction_type': 'receipt',
    'bank_id': str(bank_id), 'amount': '50', 'check_no': '', 'notes': 'جدید',
})
with app.app_context():
    new_ct = CashTransaction.query.filter_by(notes='جدید').first()
    new_ct_id = new_ct.id

r = client.get(f'/receipt/cash-transaction/delete/{new_ct_id}', follow_redirects=True)
with app.app_context():
    gone = CashTransaction.query.get(new_ct_id)
    assert gone is None, 'رکورد خارج از دورهٔ قفل باید قابل حذف باشد، اما حذف نشد!'
    print('open-period delete correctly ALLOWED')

print('\nALL AUDIT + PERIOD-LOCK TESTS PASSED')
