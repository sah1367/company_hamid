import os
import tempfile
_db_path = os.path.join(tempfile.gettempdir(), 'test_inv_val.db')
os.environ['DATABASE_URL'] = 'sqlite:///' + _db_path
os.environ['SECRET_KEY'] = 'test'

if os.path.exists(_db_path):
    os.remove(_db_path)

from app import create_app, db

app = create_app()
app.config['WTF_CSRF_ENABLED'] = False

with app.app_context():
    db.create_all()

client = app.test_client()

r = client.post('/login', data={'username': 'admin', 'password': 'admin123'}, follow_redirects=True)
assert r.status_code == 200, f'login failed: {r.status_code}'
print('login OK')

with app.app_context():
    from app.models import Currency
    usd = Currency.query.filter_by(code='USD').first()
    usd_id = usd.id

r = client.post('/treasury/banks', data={'name': 'بانک تست', 'account_no': '', 'branch': '', 'currency_id': str(usd_id)}, follow_redirects=True)
with app.app_context():
    from app.models import Bank
    bank_id = Bank.query.first().id

r = client.post('/warehouse/units/add', data={'quantity': 'عدد'}, follow_redirects=True)
with app.app_context():
    from app.models import Quantity
    unit_id = Quantity.query.first().id

r = client.post('/warehouse/categories', data={'name': 'کتگوری تست'}, follow_redirects=True)
with app.app_context():
    from app.models import Category
    cat_id = Category.query.first().id

r = client.post('/warehouse/stocks', data={'name': 'گدام تست', 'keeper': '', 'phone': '', 'address': ''}, follow_redirects=True)
with app.app_context():
    from app.models import Stock
    stock_id = Stock.query.first().id

r = client.post('/warehouse/items', data={
    'name': 'جنس ارزش‌گذاری', 'item_type': 'product', 'quantity_id': str(unit_id), 'category_id': str(cat_id),
    'sale_price': '20', 'max_price': '25', 'min_price': '8',
    'shelf_row': '', 'shelf_floor': '', 'shelf_number': '', 'is_active': '1',
}, follow_redirects=True)
with app.app_context():
    from app.models import Item
    item = Item.query.filter_by(name='جنس ارزش‌گذاری').first()
    item_id = item.id

r = client.post('/purchase/vendors', data={'name': 'فروشنده ارزش‌گذاری', 'address': '', 'book_no': '', 'phone': ''}, follow_redirects=True)
with app.app_context():
    from app.models import Vendor
    vendor = Vendor.query.filter_by(name='فروشنده ارزش‌گذاری').first()
    vendor_id, vendor_name = vendor.id, vendor.name

# فاکتور خرید ۱: ۱۰ واحد @ ۵ دالر (نرخ ارز ۶۵، هم‌راستا با نرخ پیش‌فرض افغانی)
r = client.post('/purchase/invoices', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '1',
    'vendor_name': vendor_name, 'bank_id': str(bank_id),
    'currency': 'USD', 'exchange_rate': '65', 'delivery': '',
    'loading_fee': '0', 'discount': '0', 'paid_amount': '50', 'notes': '',
    'row_item_1': str(item_id), 'row_stock_1': str(stock_id), 'row_quantity_1': str(unit_id),
    'row_available_1': '0', 'row_price_1': '5', 'row_amount_1': '10',
}, follow_redirects=True)
assert r.status_code == 200

# فاکتور خرید ۲: ۱۰ واحد دیگر @ ۹ دالر (همان نرخ ۶۵) — last_price اکنون ۹ می‌شود
r = client.post('/purchase/invoices', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '5',
    'vendor_name': vendor_name, 'bank_id': str(bank_id),
    'currency': 'USD', 'exchange_rate': '65', 'delivery': '',
    'loading_fee': '0', 'discount': '0', 'paid_amount': '90', 'notes': '',
    'row_item_1': str(item_id), 'row_stock_1': str(stock_id), 'row_quantity_1': str(unit_id),
    'row_available_1': '10', 'row_price_1': '9', 'row_amount_1': '10',
}, follow_redirects=True)
assert r.status_code == 200

with app.app_context():
    from app.models import StockBalance
    bal = StockBalance.query.filter_by(item_name='جنس ارزش‌گذاری').first()
    assert abs((bal.current_qty or 0) - 20) < 0.01, f'expected 20 units in stock, got {bal.current_qty}'
    assert abs((bal.last_price or 0) - 9) < 0.01, f'expected last_price=9, got {bal.last_price}'
    print(f'stock OK: qty={bal.current_qty}, last_price={bal.last_price}')

    from app.routes import weighted_average_cost_afn, get_default_afn_rate, balance_sheet_summary
    unit_cost_afn = weighted_average_cost_afn('جنس ارزش‌گذاری')
    afn_rate = get_default_afn_rate()
    expected_weighted_avg_unit_cost_usd = unit_cost_afn / afn_rate
    assert abs(expected_weighted_avg_unit_cost_usd - 7.0) < 0.05, \
        f'weighted average unit cost should be ~$7 ((10*5+10*9)/20), got {expected_weighted_avg_unit_cost_usd}'
    print(f'weighted_average_cost_afn OK: unit cost = ${expected_weighted_avg_unit_cost_usd:.2f} (expected ~$7)')

    old_broken_value = 20 * bal.last_price  # روش قدیمی/اشتباه (last_price) -> باید 180 بدهد
    expected_correct_value = 20 * expected_weighted_avg_unit_cost_usd  # روش درست (میانگین موزون) -> باید ~140 بدهد
    assert abs(old_broken_value - 180) < 0.5
    assert abs(expected_correct_value - 140) < 1.0

    bs = balance_sheet_summary()
    assert abs(bs['inventory'] - expected_correct_value) < 1.0, \
        f"balance_sheet_summary()['inventory'] should use weighted average (~{expected_correct_value:.2f}), got {bs['inventory']}"
    assert abs(bs['inventory'] - old_broken_value) > 30, \
        'balance sheet inventory should NOT still equal the old last_price-based valuation'
    print(f"balance_sheet_summary()['inventory'] OK: ${bs['inventory']:.2f} "
          f"(matches weighted average ~${expected_correct_value:.2f}, NOT old last_price value ${old_broken_value:.2f})")

# یک فروش کوچک تا profit_loss_report برای این جنس ردیفی بسازد
r = client.post('/sale/customers', data={'name': 'مشتری ارزش‌گذاری', 'phone': '', 'address': ''}, follow_redirects=True)
r = client.post('/sale/invoices', data={
    'j_year': '1403', 'j_month': '5', 'j_day': '6',
    'customer_name': 'مشتری ارزش‌گذاری', 'bank_id': str(bank_id),
    'currency': 'USD', 'exchange_rate': '65', 'delivery': '',
    'loading_fee': '0', 'discount': '0', 'paid_amount': '0', 'notes': '',
    'row_item_1': str(item_id), 'row_stock_1': str(stock_id), 'row_quantity_1': str(unit_id),
    'row_available_1': '20', 'row_price_1': '20', 'row_amount_1': '1',
}, follow_redirects=True)
assert r.status_code == 200

with app.app_context():

    # همان مقایسه‌ای که profit_loss_report برای COGS استفاده می‌کند، دقیقاً همین unit_cost_afn است —
    # پس ترازنامه و صورت سود و زیان اکنون از یک منبع واحد ارزش‌گذاری می‌شوند.
    from app.routes import profit_loss_report
    rows, _ = profit_loss_report()
    row = next((r for r in rows if r['name'] == 'جنس ارزش‌گذاری'), None)
    assert row is not None
    assert abs(row['unit_cost'] - unit_cost_afn) < 0.01, \
        'P&L unit_cost and the balance-sheet valuation must use the exact same weighted-average figure'
    print('profit_loss_report unit_cost OK: identical source to balance sheet valuation — no more IFRS inconsistency')

print('\nALL INVENTORY-VALUATION-CONSISTENCY TESTS PASSED')
