import os
import tempfile
_db_path = os.path.join(tempfile.gettempdir(), 'test_ledger2.db')
os.environ['DATABASE_URL'] = 'sqlite:///' + _db_path
os.environ['SECRET_KEY'] = 'test'

if os.path.exists(_db_path):
    os.remove(_db_path)

from app import create_app, db
from app.models import Currency, Bank, Customer

app = create_app()
app.config['WTF_CSRF_ENABLED'] = False

with app.app_context():
    db.create_all()

client = app.test_client()

# ورود با کاربر ادمین پیش‌فرض (توسط seed در create_app ساخته می‌شود)
r = client.post('/login', data={'username': 'admin', 'password': 'admin123'}, follow_redirects=True)
assert r.status_code == 200, f'login failed: {r.status_code}'
print('login OK')

with app.app_context():
    usd = Currency.query.filter_by(code='USD').first()
    assert usd, 'USD currency missing'
    usd_id = usd.id

# ساخت بانک
r = client.post('/treasury/banks', data={'name': 'صندوق تست', 'account_no': '', 'branch': '', 'currency_id': str(usd_id)}, follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    bank = Bank.query.filter_by(name='صندوق تست').first()
    assert bank, 'bank not created'
    bank_id = bank.id
print('bank OK, id=', bank_id)

# ساخت مشتری
r = client.post('/sale/customers', data={'name': 'مشتری تست', 'address': '', 'book_no': '', 'phone': '', 'category_id': ''}, follow_redirects=True)
assert r.status_code == 200
with app.app_context():
    cust = Customer.query.filter_by(name='مشتری تست').first()
    assert cust, 'customer not created'
    cust_id = cust.id
print('customer OK, id=', cust_id)

# ثبت یک تراکنش نقدی: رسید ۱۰۰ دالر از مشتری
r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '1',
    'party_type': 'customer', 'party_id': str(cust_id),
    'currency_id': str(usd_id), 'transaction_type': 'receipt',
    'bank_id': str(bank_id), 'amount': '100', 'check_no': '', 'notes': 'تست',
}, follow_redirects=True)
assert r.status_code == 200
print('cash_transaction create OK')

with app.app_context():
    from app.models import JournalEntry, JournalEntryLine, CashTransaction
    ct = CashTransaction.query.filter_by(party_id=cust_id).first()
    assert ct, 'cash transaction row missing'
    entries = JournalEntry.query.filter_by(source_type='cash_transaction', source_id=ct.id).all()
    assert len(entries) == 1, f'expected 1 journal entry, got {len(entries)}'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    assert len(lines) == 2, f'expected 2 lines, got {len(lines)}'
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    total_credit = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(total_debit - total_credit) < 0.01, f'unbalanced: {total_debit} vs {total_credit}'
    assert abs(total_debit - 100) < 0.01
    print('journal entry OK: 1 entry, 2 lines, balanced at', total_debit)

# صفحه تراز آزمایشی
r = client.get('/admin/trial-balance')
assert r.status_code == 200
body = r.get_data(as_text=True)
assert 'تراز است' in body, 'trial balance page does not report balanced!'
print('trial_balance page OK: reports balanced')

# صفحه دفتر کل و کدینگ حساب‌ها هم بدون خطا لود شوند
r = client.get('/admin/general-ledger')
assert r.status_code == 200
print('general_ledger page OK')

r = client.get('/admin/chart-of-accounts')
assert r.status_code == 200
print('chart_of_accounts page OK')

# ویرایش تراکنش: تغییر مبلغ به ۵۰ دالر، سند باید جایگزین شود نه تکراری
with app.app_context():
    ct = CashTransaction.query.filter_by(party_id=cust_id).first()
    ct_id = ct.id

r = client.post('/receipt/cash-transaction', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '1',
    'party_type': 'customer', 'party_id': str(cust_id),
    'currency_id': str(usd_id), 'transaction_type': 'receipt',
    'bank_id': str(bank_id), 'amount': '50', 'check_no': '', 'notes': 'تست ویرایش',
    'ct_id': str(ct_id),
}, follow_redirects=True)
assert r.status_code == 200

with app.app_context():
    from app.models import JournalEntry, JournalEntryLine
    entries = JournalEntry.query.filter_by(source_type='cash_transaction', source_id=ct_id).all()
    assert len(entries) == 1, f'edit should replace, not duplicate: got {len(entries)} entries'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    total_debit = sum(l.amount_usd for l in lines if l.is_debit)
    assert abs(total_debit - 50) < 0.01, f'expected 50 after edit, got {total_debit}'
    print('edit OK: single entry replaced with new amount 50')

# حذف تراکنش: سند باید کاملا حذف شود
r = client.get(f'/receipt/cash-transaction/delete/{ct_id}', follow_redirects=True)
with app.app_context():
    from app.models import JournalEntry
    entries = JournalEntry.query.filter_by(source_type='cash_transaction', source_id=ct_id).all()
    assert len(entries) == 0, f'delete should remove journal entry, found {len(entries)}'
    print('delete OK: journal entry removed')

print('\nALL TESTS PASSED')

# ==========================================
# تست فاکتور خرید (تعهدی: انبار/پرداختنی) و فاکتور فروش (تعهدی: دریافتنی/عاید)
# ==========================================
print('\n--- purchase & sales invoice tests ---')

r = client.post('/warehouse/units/add', data={'quantity': 'عدد'}, follow_redirects=True)
with app.app_context():
    from app.models import Quantity, Category, Stock, Item, Vendor, PurchaseInvoice, SalesInvoice
    unit = Quantity.query.first()
    assert unit, 'unit not created'
    unit_id = unit.id

r = client.post('/warehouse/categories', data={'name': 'کتگوری تست'}, follow_redirects=True)
with app.app_context():
    cat = Category.query.first()
    assert cat, 'category not created'
    cat_id = cat.id

r = client.post('/warehouse/stocks', data={'name': 'گدام تست', 'keeper': '', 'phone': '', 'address': ''}, follow_redirects=True)
with app.app_context():
    stock = Stock.query.first()
    assert stock, 'stock not created'
    stock_id = stock.id

r = client.post('/warehouse/items', data={
    'name': 'جنس تست', 'item_type': 'product', 'quantity_id': str(unit_id), 'category_id': str(cat_id),
    'sale_price': '10', 'max_price': '15', 'min_price': '8',
    'shelf_row': '', 'shelf_floor': '', 'shelf_number': '', 'is_active': '1',
}, follow_redirects=True)
with app.app_context():
    item = Item.query.first()
    assert item, 'item not created'
    item_id = item.id

r = client.post('/purchase/vendors', data={'name': 'فروشنده تست', 'address': '', 'book_no': '', 'phone': ''}, follow_redirects=True)
with app.app_context():
    vendor = Vendor.query.first()
    assert vendor, 'vendor not created'
    vendor_id, vendor_name = vendor.id, vendor.name

# فاکتور خرید: ۱۰ واحد به قیمت ۵ دالر = ۵۰ دالر، پرداخت نقدی کامل
r = client.post('/purchase/invoices', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '1',
    'vendor_name': vendor_name, 'bank_id': str(bank_id),
    'currency': 'USD', 'exchange_rate': '1', 'delivery': '',
    'loading_fee': '0', 'discount': '0', 'paid_amount': '50', 'notes': '',
    'row_item_1': str(item_id), 'row_stock_1': str(stock_id), 'row_quantity_1': str(unit_id),
    'row_available_1': '0', 'row_price_1': '5', 'row_amount_1': '10',
}, follow_redirects=True)
assert r.status_code == 200
body = r.get_data(as_text=True)
if 'فاکتور خرید ثبت شد' not in body:
    import re
    print('FLASH MESSAGES:', re.findall(r'alert alert-\w+">(.*?)</div>', body))

with app.app_context():
    pinv = PurchaseInvoice.query.first()
    assert pinv, 'purchase invoice not created'
    from app.models import JournalEntry, JournalEntryLine
    entries = JournalEntry.query.filter_by(source_type='purchase_invoice', source_id=pinv.id).all()
    assert len(entries) == 1, f'expected 1 entry got {len(entries)}'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    td = sum(l.amount_usd for l in lines if l.is_debit)
    tc = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(td - tc) < 0.01, f'purchase invoice entry unbalanced {td} vs {tc}'
    assert abs(td - 100) < 0.01, f'expected total debit 100 (50 accrual + 50 settlement), got {td}'
    print('purchase invoice GL OK: balanced at', td)

# فاکتور فروش: ۵ واحد به قیمت ۸ دالر = ۴۰ دالر، بدون پرداخت (تماما نسیه)
r = client.post('/sale/invoices', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '2',
    'customer_name': 'مشتری تست', 'bank_id': str(bank_id),
    'currency': 'USD', 'exchange_rate': '1', 'delivery': '',
    'loading_fee': '0', 'discount': '0', 'paid_amount': '0', 'notes': '',
    'row_item_1': str(item_id), 'row_stock_1': str(stock_id), 'row_quantity_1': str(unit_id),
    'row_available_1': '10', 'row_price_1': '8', 'row_amount_1': '5',
}, follow_redirects=True)
assert r.status_code == 200
body = r.get_data(as_text=True)
if 'فاکتور فروش ثبت شد' not in body:
    import re
    print('FLASH MESSAGES:', re.findall(r'alert alert-\w+">(.*?)</div>', body))

with app.app_context():
    sinv = SalesInvoice.query.first()
    assert sinv, 'sales invoice not created'
    entries = JournalEntry.query.filter_by(source_type='sales_invoice', source_id=sinv.id).all()
    assert len(entries) == 1, f'expected 1 entry got {len(entries)}'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    td = sum(l.amount_usd for l in lines if l.is_debit)
    tc = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(td - tc) < 0.01, f'sales invoice entry unbalanced {td} vs {tc}'
    assert abs(td - 40) < 0.01, f'expected total 40, got {td}'
    print('sales invoice GL OK: balanced at', td)

# تراز آزمایشی نهایی باید همچنان موازنه باشد
r = client.get('/admin/trial-balance')
body = r.get_data(as_text=True)
assert 'تراز است' in body, 'trial balance unbalanced after invoices!'
print('final trial_balance OK: still balanced after purchase+sales invoices')

print('\nALL EXTENDED TESTS PASSED')

# ==========================================
# تست انتقال بین بانک‌ها + حذف فاکتور فروش (باید سند را کاملا حذف کند)
# ==========================================
print('\n--- bank transfer + invoice delete tests ---')

r = client.post('/treasury/banks', data={'name': 'بانک دوم', 'account_no': '', 'branch': '', 'currency_id': str(usd_id)}, follow_redirects=True)
with app.app_context():
    from app.models import Bank as BankModel
    bank2 = BankModel.query.filter_by(name='بانک دوم').first()
    assert bank2, 'second bank not created'
    bank2_id = bank2.id

r = client.post('/receipt/bank-transfer', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '3',
    'from_bank_id': str(bank_id), 'from_currency_id': str(usd_id), 'amount': '20',
    'to_bank_id': str(bank2_id), 'to_currency_id': str(usd_id),
    'exchange_rate': '1', 'converted_amount': '20', 'notes': '',
}, follow_redirects=True)
assert r.status_code == 200
body = r.get_data(as_text=True)
if 'رکورد ثبت شد' not in body:
    import re
    print('FLASH MESSAGES:', re.findall(r'alert alert-\w+">(.*?)</div>', body))

with app.app_context():
    from app.models import BankTransfer, JournalEntry, JournalEntryLine
    bt = BankTransfer.query.first()
    assert bt, 'bank transfer not created'
    entries = JournalEntry.query.filter_by(source_type='bank_transfer', source_id=bt.id).all()
    assert len(entries) == 1, f'expected 1 entry got {len(entries)}'
    lines = JournalEntryLine.query.filter_by(journal_entry_id=entries[0].id).all()
    td = sum(l.amount_usd for l in lines if l.is_debit)
    tc = sum(l.amount_usd for l in lines if not l.is_debit)
    assert abs(td - tc) < 0.01, f'bank transfer entry unbalanced {td} vs {tc}'
    assert abs(td - 20) < 0.01, f'expected 20, got {td}'
    print('bank transfer GL OK: balanced at', td)

r = client.get('/admin/trial-balance')
assert 'تراز است' in r.get_data(as_text=True)
print('trial balance still OK after bank transfer')

# حذف فاکتور فروش قبلی — سند مربوطه باید کاملا حذف شود
with app.app_context():
    from app.models import SalesInvoice
    sinv = SalesInvoice.query.first()
    sinv_id = sinv.id

r = client.get(f'/sale/invoices/delete/{sinv_id}', follow_redirects=True)
with app.app_context():
    entries = JournalEntry.query.filter_by(source_type='sales_invoice', source_id=sinv_id).all()
    assert len(entries) == 0, f'sales invoice delete should remove journal entry, found {len(entries)}'
    print('sales invoice delete OK: journal entry removed')

r = client.get('/admin/trial-balance')
assert 'تراز است' in r.get_data(as_text=True)
print('trial balance still OK after deleting sales invoice')

print('\nALL BANK-TRANSFER & DELETE TESTS PASSED')
