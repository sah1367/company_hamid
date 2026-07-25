import os
import tempfile
_db_path = os.path.join(tempfile.gettempdir(), 'test_maker_checker.db')
os.environ['DATABASE_URL'] = 'sqlite:///' + _db_path
os.environ['SECRET_KEY'] = 'test'

if os.path.exists(_db_path):
    os.remove(_db_path)

from app import create_app, db

app = create_app()
app.config['WTF_CSRF_ENABLED'] = False

with app.app_context():
    db.create_all()
    from app.models import ApprovalSetting
    db.session.add(ApprovalSetting(threshold_usd=500))
    db.session.commit()

client = app.test_client()

r = client.post('/login', data={'username': 'admin', 'password': 'admin123'}, follow_redirects=True)
assert r.status_code == 200
print('admin login OK')

with app.app_context():
    from app.models import Currency, Bank
    usd = Currency.query.filter_by(code='USD').first()
    usd_id = usd.id

r = client.post('/treasury/banks', data={'name': 'بانک تست', 'account_no': '', 'branch': '', 'currency_id': str(usd_id)}, follow_redirects=True)
with app.app_context():
    bank_id = Bank.query.first().id

r = client.post('/sale/customers', data={'name': 'مشتری بزرگ', 'phone': '', 'address': ''}, follow_redirects=True)
with app.app_context():
    from app.models import Customer
    customer_id = Customer.query.first().id

# یک برد/رسید بزرگ ($۶۰۰ — بالای آستانهٔ پیش‌فرض ۵۰۰) به عنوان ادمین می‌سازیم
r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '2', 'j_day': '1',
    'party_type': 'customer', 'party_id': str(customer_id),
    'transaction_type': 'receipt', 'currency_id': str(usd_id),
    'amount': '600', 'bank_id': str(bank_id), 'notes': 'رسید بزرگ آزمایشی',
}, follow_redirects=True)
assert r.status_code == 200

with app.app_context():
    from app.models import CashTransaction, PendingApproval
    ct = CashTransaction.query.filter_by(notes='رسید بزرگ آزمایشی').first()
    assert ct is not None
    ct_id = ct.id
print('large ($600) cash transaction created OK, id=', ct_id)

# ===== ۱) تلاش برای حذف توسط خودِ ادمین (که این رکورد را ساخته) — باید در صف بیفتد =====
r = client.get(f'/receipt/cash-transaction/delete/{ct_id}', follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    ct = CashTransaction.query.get(ct_id)
    assert ct is not None, 'record must NOT be deleted yet — it should be queued for approval'
    pa = PendingApproval.query.filter_by(model_name='cash_transaction', record_id=ct_id).first()
    assert pa is not None and pa.status == 'pending', 'a pending approval must have been created'
    assert abs(pa.amount_usd - 600) < 0.01
    assert pa.requested_by == 'admin'
    pa_id = pa.id
print('deletion correctly blocked and queued for approval (record still exists)')

# ===== ۲) تلاش برای دوباره حذف کردن — نباید صف تکراری بسازد =====
r = client.get(f'/receipt/cash-transaction/delete/{ct_id}', follow_redirects=True)
with app.app_context():
    count = PendingApproval.query.filter_by(model_name='cash_transaction', record_id=ct_id).count()
    assert count == 1, f'expected exactly 1 pending approval (no duplicates), got {count}'
print('re-attempting delete did not create a duplicate pending request')

# ===== ۳) تلاش ادمین برای تأیید درخواست خودش — باید رد شود (جداسازی وظایف) =====
r = client.get(f'/admin/approvals/decide/{pa_id}/approve', follow_redirects=True)
with app.app_context():
    pa = PendingApproval.query.get(pa_id)
    assert pa.status == 'pending', 'admin must NOT be able to approve their own deletion request'
print('segregation of duties enforced: requester cannot approve their own request')

# ===== ۴) ساخت یک کاربر دوم با صلاحیت تأیید (checker)، غیر از ادمین =====
r = client.post('/admin/users', data={
    'username': 'checker1', 'full_name': 'کاربر تأییدکننده', 'password': 'pass123',
    'role': 'user', 'is_active': '1', 'can_approve': '1',
}, follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    from app.models import User
    checker = User.query.filter_by(username='checker1').first()
    assert checker is not None and checker.can_approve is True
print('checker1 user created with can_approve=True')

# خروج ادمین، ورود checker1
client.get('/logout')
r = client.post('/login', data={'username': 'checker1', 'password': 'pass123'}, follow_redirects=True)
assert r.status_code == 200
print('checker1 login OK')

# ===== ۵) تأیید checker1 روی درخواست ادمین — باید موفق شود =====
r = client.get(f'/admin/approvals/decide/{pa_id}/approve', follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    pa = PendingApproval.query.get(pa_id)
    assert pa.status == 'approved', f'expected approved, got {pa.status}'
    assert pa.decided_by == 'checker1'
print('checker1 successfully approved the deletion request')

# ===== ۶) اکنون دوباره روی دکمهٔ حذف کلیک می‌شود (توسط checker1) — این‌بار باید واقعاً حذف شود =====
r = client.get(f'/receipt/cash-transaction/delete/{ct_id}', follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    ct = CashTransaction.query.get(ct_id)
    assert ct is None, 'record should now actually be deleted (approval was granted)'
    pa = PendingApproval.query.get(pa_id)
    assert pa.status == 'executed', f'expected executed, got {pa.status}'
    from app.models import JournalEntry
    je = JournalEntry.query.filter_by(source_type='cash_transaction', source_id=ct_id).first()
    assert je is None, 'GL entry for the deleted transaction should be reversed too'
print('approved deletion correctly executed: record gone, GL entry reversed, status=executed')

# ===== ۷) یک تراکنش کوچک ($۵۰ — زیر آستانه) باید بدون هیچ تأییدی فوری حذف شود =====
r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '2', 'j_day': '2',
    'party_type': 'customer', 'party_id': str(customer_id),
    'transaction_type': 'receipt', 'currency_id': str(usd_id),
    'amount': '50', 'bank_id': str(bank_id), 'notes': 'رسید کوچک آزمایشی',
}, follow_redirects=True)
with app.app_context():
    from app.models import CashTransaction as CT2
    small_ct = CT2.query.filter_by(notes='رسید کوچک آزمایشی').first()
    small_id = small_ct.id
r = client.get(f'/receipt/cash-transaction/delete/{small_id}', follow_redirects=True)
with app.app_context():
    from app.models import CashTransaction as CT3
    assert CT3.query.get(small_id) is None, 'small transactions under threshold should delete immediately, no approval needed'
    count_pending = PendingApproval.query.filter_by(model_name='cash_transaction', record_id=small_id, status='pending').count()
    assert count_pending == 0
print('below-threshold deletion correctly bypassed the approval queue entirely')

print('\nALL MAKER-CHECKER TESTS PASSED')
