# ==========================================
# موتور ثبت سند حسابداری دوطرفه (Double-Entry Posting Engine)
# ==========================================
# این فایل مسئول دو کار است:
#   ۱) تعریف/ساخت خودکار کدینگ حساب‌ها (Chart of Accounts) در صورت نبود آن
#   ۲) ثبت سند حسابداری برای هر رویداد پولی (فاکتور، تراکنش نقدی، مصرف، ...)
#      با تضمین اینکه جمع بدهکار = جمع بستانکار (اصل موازنه حسابداری دوطرفه)
#
# تمام مبالغ به دالر (USD) ثبت می‌شوند تا دفتر کل و تراز آزمایشی یک واحد پول واحد
# داشته باشند؛ توابع فراخواننده (در routes.py) باید مبلغ معادل دالر را از قبل
# محاسبه کرده و به این توابع بدهند (همان الگویی که already در amount_to_usd /
# total_amount_usd سراسر برنامه استفاده شده است).
import jdatetime
from datetime import date as _date
from . import db
from .models import Account, JournalEntry, JournalEntryLine

# ------------------------------------------
# کدینگ پایه حساب‌ها — در اولین اجرا (یا با اجرای migrate_add_ledger.py) ساخته می‌شود
# ------------------------------------------
DEFAULT_ACCOUNTS = [
    # code, name, type, normal_balance, parent_code, is_control, subsidiary_party_type
    ('1000', 'دارایی‌های جاری', 'asset', 'debit', None, False, None),
    ('1010', 'نقد و بانک', 'asset', 'debit', '1000', True, 'bank'),
    ('1200', 'حساب‌های دریافتنی — مشتریان', 'asset', 'debit', '1000', True, 'customer'),
    ('1300', 'موجودی انبار', 'asset', 'debit', '1000', False, None),
    ('1450', 'حساب قرضه‌ها (قرض‌دهندگان/قرض‌گیرندگان)', 'asset', 'debit', '1000', True, 'borrower'),

    ('1500', 'دارایی‌های ثابت', 'asset', 'debit', None, False, None),
    ('1590', 'استهلاک انباشته (کاهنده دارایی)', 'asset', 'credit', '1500', False, None),

    ('2000', 'بدهی‌های جاری', 'liability', 'credit', None, False, None),
    ('2100', 'حساب‌های پرداختنی — فروشندگان', 'liability', 'credit', '2000', True, 'vendor'),

    ('3000', 'سرمایه', 'equity', 'credit', None, False, None),
    ('3100', 'آورده صاحبان سرمایه', 'equity', 'credit', '3000', False, None),
    ('3200', 'برداشت صاحبان سرمایه', 'equity', 'debit', '3000', False, None),
    ('3900', 'سود/زیان انباشته', 'equity', 'credit', '3000', False, None),
    # رفع کمبود شماره ۱ بررسی بین‌المللی (۲۰۲۶-۰۷-۲۲): وقتی ترازنامه از دفتر کل تغذیه می‌شود،
    # مابه‌التفاوت مانده‌های زیردفترهای قدیمی (که پیش از این تاریخ خارج از دفتر کل جمع می‌شدند)
    # با مانده‌های واقعی دفتر کل، یک‌بار در این حساب شفاف ثبت می‌شود — نه پنهان در یک رقم
    # موازنه‌کننده بی‌نام. سند مربوطه را migrate_gl_opening_balances.py می‌سازد.
    ('3950', 'تعدیل افتتاحیهٔ اتصال زیردفترها به دفتر کل', 'equity', 'credit', '3000', False, None),

    ('4000', 'عواید', 'revenue', 'credit', None, False, None),
    ('4100', 'عواید فروش', 'revenue', 'credit', '4000', False, None),
    ('4900', 'سایر عواید', 'revenue', 'credit', '4000', False, None),
    ('4950', 'سود فروش دارایی ثابت', 'revenue', 'credit', '4900', False, None),

    ('5000', 'هزینه‌ها', 'expense', 'debit', None, False, None),
    ('5100', 'بهای تمام‌شده کالای فروخته‌شده', 'expense', 'debit', '5000', False, None),
    # نکته: چون سیستم هنوز تعهدی معاش (Salary Payable) ندارد، تراکنش‌های نقدی با کارمندان
    # مستقیماً به هزینه معاش ثبت می‌شوند (مبنای نقدی) — به‌جای یک حساب دریافتنی بی‌معنا.
    ('6000', 'هزینه معاش', 'expense', 'debit', '5000', True, 'employee'),
    ('6100', 'مصارف عمومی', 'expense', 'debit', '5000', True, 'expense_category'),
    ('6900', 'هزینه استهلاک', 'expense', 'debit', '5000', False, None),
    ('6950', 'زیان فروش دارایی ثابت', 'expense', 'debit', '5000', False, None),
    ('7000', 'تفاوت تبدیل اسعار (سود/زیان صرافی)', 'expense', 'debit', '5000', False, None),
]


def ensure_chart_of_accounts():
    """اگر کدینگ حساب‌ها خالی/ناقص باشد، حساب‌های پایه بالا را می‌سازد. idempotent است — چند بار اجرا مشکلی ندارد."""
    by_code = {a.code: a for a in Account.query.all()}
    for code, name, acc_type, normal, parent_code, is_control, party_type in DEFAULT_ACCOUNTS:
        if code in by_code:
            continue
        parent = by_code.get(parent_code) if parent_code else None
        acc = Account(code=code, name=name, account_type=acc_type, normal_balance=normal,
                      parent_id=parent.id if parent else None, is_control=is_control,
                      subsidiary_party_type=party_type, is_system=True, is_active=True)
        db.session.add(acc)
        db.session.flush()
        by_code[code] = acc
    db.session.commit()
    return by_code


def get_account(code):
    """حساب را با کد آن برمی‌گرداند؛ اگر کدینگ پایه هنوز ساخته نشده، اول می‌سازد.
    توجه: عمداً کش نمی‌شود — چون یک شیء SQLAlchemy از یک session قدیمی در session
    بعدی (ریکوئست بعدی) detached می‌شود و خطای DetachedInstanceError می‌دهد."""
    acc = Account.query.filter_by(code=code).first()
    if not acc:
        ensure_chart_of_accounts()
        acc = Account.query.filter_by(code=code).first()
    return acc


def get_bank_account(bank):
    """
    هر بانک/صندوق یک زیرحساب زیر «۱۰۱۰ نقد و بانک» دارد (کد خودکار 1010-<bank_id>).
    اگر هنوز ساخته نشده باشد، همین‌جا ساخته می‌شود.
    """
    if not bank:
        return None
    code = f'1010-{bank.id}'
    acc = Account.query.filter_by(code=code).first()
    if not acc:
        parent = get_account('1010')
        acc = Account(code=code, name=f'نقد/بانک — {bank.name}', account_type='asset',
                      normal_balance='debit', parent_id=parent.id if parent else None,
                      is_control=False, is_system=False, is_active=True)
        db.session.add(acc)
        db.session.flush()
    return acc


def get_expense_category_account(category):
    """هر کتگوری مصرف یک زیرحساب زیر «۶۱۰۰ مصارف عمومی» دارد."""
    if not category:
        return get_account('6100')
    code = f'6100-{category.id}'
    acc = Account.query.filter_by(code=code).first()
    if not acc:
        parent = get_account('6100')
        acc = Account(code=code, name=f'مصارف — {category.name}', account_type='expense',
                      normal_balance='debit', parent_id=parent.id if parent else None,
                      is_control=False, is_system=False, is_active=True)
        db.session.add(acc)
        db.session.flush()
    return acc


PARTY_CONTROL_ACCOUNT = {
    'customer': '1200',
    'vendor': '2100',
    'employee': '6000',   # مبنای نقدی: پرداخت/دریافت نقدی با کارمند = هزینه معاش
    'borrower': '1450',
}


def get_party_account(party_type):
    code = PARTY_CONTROL_ACCOUNT.get(party_type)
    return get_account(code) if code else None


class UnbalancedEntryError(Exception):
    pass


def post_journal_entry(date, jy, jm, jd, description, lines, source_type, source_id, created_by=None):
    """
    یک سند حسابداری می‌سازد. lines لیستی از دیکشنری است، هر کدام یکی از این کلیدها را دارد:
      {'account': Account, 'debit': amount_usd}  یا  {'account': Account, 'credit': amount_usd}
    به‌علاوه اختیاری: party_type, party_id, description (شرح سطر)
    اگر جمع بدهکار != جمع بستانکار (با تلورانس ۰٫۰۱ دالر برای خطای گرد کردن)، خطا می‌دهد
    و هیچ‌چیز ثبت نمی‌شود — این همان قید اصلی حسابداری دوطرفه است.
    """
    total_debit = sum(l.get('debit', 0) or 0 for l in lines)
    total_credit = sum(l.get('credit', 0) or 0 for l in lines)
    if abs(total_debit - total_credit) > 0.01:
        raise UnbalancedEntryError(
            f'سند موازنه نیست: بدهکار={total_debit:.2f} بستانکار={total_credit:.2f} ({source_type}#{source_id})')

    entry = JournalEntry(date=date, j_year=jy, j_month=jm, j_day=jd, description=description,
                          source_type=source_type, source_id=source_id, created_by=created_by)
    db.session.add(entry)
    db.session.flush()

    for l in lines:
        debit = l.get('debit') or 0
        credit = l.get('credit') or 0
        if not debit and not credit:
            continue
        db.session.add(JournalEntryLine(
            journal_entry_id=entry.id, account_id=l['account'].id,
            is_debit=bool(debit), amount_usd=debit or credit,
            party_type=l.get('party_type'), party_id=l.get('party_id'),
            description=l.get('description'),
        ))
    return entry


def reverse_journal_entries(source_type, source_id):
    """
    سندهای قبلی متصل به یک رویداد منبع را حذف می‌کند — برای الگوی «ویرایش = لغو اثر قبلی
    + اعمال دوباره» که در بقیه برنامه (adjust_balance/adjust_bank_balance) هم استفاده شده.
    توجه: این کار سابقه سند حذف‌شده را نگه نمی‌دارد؛ برای ردگیری کامل تغییرات (Audit Trail)
    باید جداگانه اقدام شود (کمبود شماره ۳ در بررسی قبلی).
    """
    entries = JournalEntry.query.filter_by(source_type=source_type, source_id=source_id).all()
    for e in entries:
        db.session.delete(e)


# ==========================================
# سازنده‌های سند برای هر نوع رویداد — هرکدام یک لیست از سطرها می‌سازند و post_journal_entry
# را صدا می‌زنند. توابع routes.py این‌ها را بعد از commit اثر «قدیمی» برنامه (تعدیل موجودی
# بانک و ...) صدا می‌زنند، دقیقاً با همان مبلغ معادل دالر که آن توابع محاسبه می‌کنند.
# قاعده جهت (برای همه طرف‌حساب‌ها یکسان، چه AR چه AP چه هزینه، چون هر سه در سمت
# «طبیعی بدهکار» یا نتیجه معادل قرار می‌گیرند — نگاه کنید به توضیح در پاسخ به کاربر):
#   برد/پرداخت به طرف (payment)  → بدهکار: حساب طرف   / بستانکار: بانک
#   رسید/دریافت از طرف (receipt) → بدهکار: بانک        / بستانکار: حساب طرف
# ==========================================

def post_cash_transaction(ct, amount_usd, created_by=None):
    """CashTransaction: برد/رسید نقدی بین بانک و مشتری/فروشنده/کارمند/قرض‌گیرنده."""
    if not ct.bank_id or not amount_usd:
        return
    bank_acc = get_bank_account(ct.bank)
    party_acc = get_party_account(ct.party_type)
    if not bank_acc or not party_acc:
        return
    if ct.transaction_type == 'payment':
        lines = [
            {'account': party_acc, 'debit': amount_usd, 'party_type': ct.party_type, 'party_id': ct.party_id},
            {'account': bank_acc, 'credit': amount_usd},
        ]
    else:  # receipt
        lines = [
            {'account': bank_acc, 'debit': amount_usd},
            {'account': party_acc, 'credit': amount_usd, 'party_type': ct.party_type, 'party_id': ct.party_id},
        ]
    post_journal_entry(ct.date, ct.j_year, ct.j_month, ct.j_day,
                        f'برد/رسید #{ct.id}', lines, 'cash_transaction', ct.id, created_by)


def post_capital_contribution(txn, amount_usd, created_by=None):
    """
    آوردهٔ (سرمایه‌گذاری) صاحب سرمایه به شرکت: بدهکار بانک/صندوق، بستانکار «۳۱۰۰
    آورده صاحبان سرمایه». رفع کمبود شماره ۷ بررسی بین‌المللی — سرمایه واقعی صاحبان
    اکنون به‌طور مستقل در دفتر کل ردیابی می‌شود، نه یک رقم موازنه‌کنندهٔ ترازنامه.
    """
    if not txn.bank_id or not amount_usd:
        return
    bank_acc = get_bank_account(txn.bank)
    equity_acc = get_account('3100')
    if not bank_acc:
        return
    lines = [
        {'account': bank_acc, 'debit': amount_usd},
        {'account': equity_acc, 'credit': amount_usd},
    ]
    post_journal_entry(txn.date, txn.j_year, txn.j_month, txn.j_day,
                        f'آورده صاحب سرمایه — {txn.owner_name or ""}', lines,
                        'capital_transaction', txn.id, created_by)


def post_capital_withdrawal(txn, amount_usd, created_by=None):
    """
    برداشت صاحب سرمایه از شرکت: بدهکار «۳۲۰۰ برداشت صاحبان سرمایه» (حساب کاهندهٔ
    سرمایه، مشابه Drawings)، بستانکار بانک/صندوق.
    """
    if not txn.bank_id or not amount_usd:
        return
    bank_acc = get_bank_account(txn.bank)
    drawings_acc = get_account('3200')
    if not bank_acc:
        return
    lines = [
        {'account': drawings_acc, 'debit': amount_usd},
        {'account': bank_acc, 'credit': amount_usd},
    ]
    post_journal_entry(txn.date, txn.j_year, txn.j_month, txn.j_day,
                        f'برداشت صاحب سرمایه — {txn.owner_name or ""}', lines,
                        'capital_transaction', txn.id, created_by)


def post_sales_invoice(inv, invoice_total_usd, paid_usd, created_by=None):
    """
    فاکتور فروش: به محض صدور، کل مبلغ فاکتور به‌عنوان عاید شناسایی و به حساب مشتری بار
    می‌شود (مبنای تعهدی)؛ اگر همان لحظه هم مبلغی پرداخت شده باشد، بخش پرداخت‌شده جدا
    بین بانک و مشتری هم ثبت می‌شود.
    توجه: بهای تمام‌شده کالای فروخته‌شده (COGS) در این نسخه هنوز به دفتر کل وصل نیست
    (چون روش قیمت‌گذاری انبار فعلی یعنی «آخرین قیمت خرید» خودش یک کمبود جداگانه است —
    ببینید بند ۵ بررسی قبلی؛ بعد از اصلاح روش هزینه‌یابی انبار، این‌جا هم تکمیل می‌شود).
    """
    if not invoice_total_usd:
        return
    ar_acc = get_account('1200')
    revenue_acc = get_account('4100')
    lines = [
        {'account': ar_acc, 'debit': invoice_total_usd, 'party_type': 'customer', 'party_id': inv.customer_id},
        {'account': revenue_acc, 'credit': invoice_total_usd},
    ]
    if paid_usd and inv.bank_id:
        bank_acc = get_bank_account(inv.bank)
        if bank_acc:
            lines.append({'account': bank_acc, 'debit': paid_usd})
            lines.append({'account': ar_acc, 'credit': paid_usd, 'party_type': 'customer', 'party_id': inv.customer_id})
    post_journal_entry(inv.date, inv.j_year, inv.j_month, inv.j_day,
                        f'فاکتور فروش #{inv.invoice_no}', lines, 'sales_invoice', inv.id, created_by)


def post_purchase_invoice(inv, invoice_total_usd, paid_usd, created_by=None):
    """فاکتور خرید: کالا به موجودی انبار اضافه و بدهی به فروشنده شناسایی می‌شود (مبنای تعهدی)."""
    if not invoice_total_usd:
        return
    inv_acc = get_account('1300')
    ap_acc = get_account('2100')
    lines = [
        {'account': inv_acc, 'debit': invoice_total_usd},
        {'account': ap_acc, 'credit': invoice_total_usd, 'party_type': 'vendor', 'party_id': inv.vendor_id},
    ]
    if paid_usd and inv.bank_id:
        bank_acc = get_bank_account(inv.bank)
        if bank_acc:
            lines.append({'account': ap_acc, 'debit': paid_usd, 'party_type': 'vendor', 'party_id': inv.vendor_id})
            lines.append({'account': bank_acc, 'credit': paid_usd})
    post_journal_entry(inv.date, inv.j_year, inv.j_month, inv.j_day,
                        f'فاکتور خرید #{inv.invoice_no}', lines, 'purchase_invoice', inv.id, created_by)


def post_expense_detail(ed, amount_usd, created_by=None):
    if not ed.bank_id or not amount_usd:
        return
    bank_acc = get_bank_account(ed.bank)
    expense_acc = get_expense_category_account(ed.category)
    if not bank_acc:
        return
    lines = [
        {'account': expense_acc, 'debit': amount_usd},
        {'account': bank_acc, 'credit': amount_usd},
    ]
    post_journal_entry(ed.date, ed.j_year, ed.j_month, ed.j_day,
                        f'مصرف — {ed.recipient}', lines, 'expense_detail', ed.id, created_by)


def post_revenue_detail(rd, amount_usd, created_by=None):
    if not rd.bank_id or not amount_usd:
        return
    bank_acc = get_bank_account(rd.bank)
    revenue_acc = get_account('4900')
    if not bank_acc:
        return
    lines = [
        {'account': bank_acc, 'debit': amount_usd},
        {'account': revenue_acc, 'credit': amount_usd},
    ]
    post_journal_entry(rd.date, rd.j_year, rd.j_month, rd.j_day,
                        f'عواید متفرقه — {rd.recipient}', lines, 'revenue_detail', rd.id, created_by)


def post_salary_payment(sp, amount_usd, created_by=None):
    if not sp.bank_id or not amount_usd:
        return
    bank_acc = get_bank_account(sp.bank)
    salary_acc = get_account('6000')
    if not bank_acc:
        return
    lines = [
        {'account': salary_acc, 'debit': amount_usd, 'party_type': 'employee', 'party_id': sp.employee_id},
        {'account': bank_acc, 'credit': amount_usd},
    ]
    post_journal_entry(sp.date, sp.j_year, sp.j_month, sp.j_day,
                        f'پرداخت معاش #{sp.id}', lines, 'salary_payment', sp.id, created_by)


def post_fixed_asset_purchase(asset, cost_usd, created_by=None):
    """
    خرید دارایی ثابت: فقط وقتی که مبلغ از یک بانک/صندوق پرداخت شده باشد سند ساخته
    می‌شود (مطابق همان الگویی که برای ExpenseDetail/RevenueDetail استفاده شده —
    بدون بانک انتخاب‌شده، منبع پرداخت معلوم نیست و سندی ساخته نمی‌شود).
    """
    if not asset.bank_id or not cost_usd:
        return
    bank_acc = get_bank_account(asset.bank)
    asset_acc = get_account('1500')
    if not bank_acc:
        return
    lines = [
        {'account': asset_acc, 'debit': cost_usd},
        {'account': bank_acc, 'credit': cost_usd},
    ]
    post_journal_entry(asset.date, asset.j_year, asset.j_month, asset.j_day,
                        f'خرید دارایی ثابت — {asset.name}', lines, 'fixed_asset_purchase', asset.id, created_by)


def post_fixed_asset_depreciation(dep, amount_usd, created_by=None):
    """هزینهٔ استهلاک یک دارایی ثابت را ثبت می‌کند: بدهکار «هزینه استهلاک» / بستانکار «استهلاک انباشته»."""
    if not amount_usd:
        return
    expense_acc = get_account('6900')
    accum_acc = get_account('1590')
    asset_name = dep.asset.name if dep.asset else ''
    lines = [
        {'account': expense_acc, 'debit': amount_usd},
        {'account': accum_acc, 'credit': amount_usd},
    ]
    post_journal_entry(dep.date, dep.j_year, dep.j_month, dep.j_day,
                        f'هزینه استهلاک — {asset_name}', lines,
                        'fixed_asset_depreciation', dep.id, created_by)


def post_fixed_asset_disposal(asset, disposal_date, jy, jm, jd, proceeds_usd, gain_loss_usd, created_by=None):
    """
    سند فروش/اسقاط یک دارایی ثابت — دارایی از دفاتر خارج می‌شود:
      بدهکار ۱۵۹۰ (پاک کردن استهلاک انباشتهٔ ثبت‌شدهٔ آن دارایی)
      بستانکار ۱۵۰۰ (خارج کردن قیمت خرید از دارایی‌های ثابت)
      بدهکار بانک دریافت‌کننده (اگر مبلغی دریافت و به بانک واریز شده)
      بدهکار «زیان فروش دارایی» یا بستانکار «سود فروش دارایی» — رقم موازنه‌کننده
        (= مبلغ دریافتی منهای ارزش دفتری در لحظهٔ فروش)
    """
    cost_usd = asset.purchase_price_usd or 0.0
    accum_usd = asset.accumulated_depreciation_usd or 0.0
    proceeds_usd = proceeds_usd or 0.0
    gain_loss_usd = gain_loss_usd or 0.0

    lines = []
    if accum_usd:
        lines.append({'account': get_account('1590'), 'debit': accum_usd})
    if cost_usd:
        lines.append({'account': get_account('1500'), 'credit': cost_usd})

    bank_acc = get_bank_account(asset.disposal_bank) if asset.disposal_bank_id else None
    if proceeds_usd and bank_acc:
        lines.append({'account': bank_acc, 'debit': proceeds_usd})

    if gain_loss_usd > 0.005:
        lines.append({'account': get_account('4950'), 'credit': gain_loss_usd})
    elif gain_loss_usd < -0.005:
        lines.append({'account': get_account('6950'), 'debit': -gain_loss_usd})

    if not lines:
        return
    post_journal_entry(disposal_date, jy, jm, jd,
                        f'فروش/اسقاط دارایی ثابت — {asset.name}', lines,
                        'fixed_asset_disposal', asset.id, created_by)


def post_bank_transfer(bt, from_usd, to_usd, created_by=None):
    """انتقال بین بانک‌ها بدون اثر روی سود/زیان است؛ اگر تبدیل ارز باعث اختلاف دالری شود، مابه‌التفاوت به حساب تفاوت تبدیل اسعار می‌رود."""
    if not from_usd:
        return
    from_acc = get_bank_account(bt.from_bank)
    to_acc = get_bank_account(bt.to_bank)
    if not from_acc or not to_acc:
        return
    diff = round((to_usd or 0) - from_usd, 2)
    lines = [
        {'account': to_acc, 'debit': to_usd or from_usd},
        {'account': from_acc, 'credit': from_usd},
    ]
    if diff:
        fx_acc = get_account('7000')
        if diff > 0:
            lines.append({'account': fx_acc, 'credit': diff})
        else:
            lines.append({'account': fx_acc, 'debit': -diff})
    post_journal_entry(bt.date, bt.j_year, bt.j_month, bt.j_day,
                        f'انتقال بین بانک‌ها #{bt.id}', lines, 'bank_transfer', bt.id, created_by)


# ==========================================
# اتصال مسیرهای قدیمیِ برد/رسید به دفتر کل (رفع کمبود شماره ۱ بررسی بین‌المللی، ۲۰۲۶-۰۷-۲۲)
# ==========================================

def post_customer_transfer(tr, amount_usd, created_by=None):
    """
    انتقال مانده بین دو مشتری — بدون اثر بانکی. هر دو طرف روی همان حساب کنترلی
    ۱۲۰۰ (دریافتنی مشتریان) ثبت می‌شوند، فقط با party_id متفاوت؛ اثر خالص روی
    مانده کل ۱۲۰۰ صفر است (فقط جابجایی داخلی بین دو زیرحساب مشتری).
    جهت دقیقاً هم‌قرارداد با customer_balance_by_currency است: برای مشتری مبدا،
    «payment» دقیقاً مثل CashTransaction نوع payment (بدهکار ۱۲۰۰) عمل می‌کند؛
    مشتری مقصد برعکس آن است.
    """
    if not amount_usd:
        return
    ar_acc = get_account('1200')
    if tr.transaction_type == 'payment':
        lines = [
            {'account': ar_acc, 'debit': amount_usd, 'party_type': 'customer', 'party_id': tr.from_customer_id},
            {'account': ar_acc, 'credit': amount_usd, 'party_type': 'customer', 'party_id': tr.to_customer_id},
        ]
    else:  # receipt
        lines = [
            {'account': ar_acc, 'credit': amount_usd, 'party_type': 'customer', 'party_id': tr.from_customer_id},
            {'account': ar_acc, 'debit': amount_usd, 'party_type': 'customer', 'party_id': tr.to_customer_id},
        ]
    post_journal_entry(tr.date, tr.j_year, tr.j_month, tr.j_day,
                        f'انتقال بین مشتریان #{tr.id}', lines, 'customer_transfer', tr.id, created_by)


def post_customer_payment(cp, party_usd, bank_usd, created_by=None):
    """
    برد/رسید با تبدیل ارز — نسخهٔ پیشرفته‌تر CashTransaction: مبلغ سمت طرف‌حساب
    (به pay_currency) و سمت بانک (به account_currency) ممکن است، به‌خاطر نرخ
    تبدیل خود رکورد، دو رقم دلاری متفاوت بدهند؛ اختلاف به حساب «تفاوت تبدیل
    اسعار» (۷۰۰۰) می‌رود تا سند همیشه موازنه بماند (همان الگوی post_bank_transfer).
    party_type می‌تواند customer/vendor/employee/borrower باشد — get_party_account
    مسیر درست را (۱۲۰۰/۲۱۰۰/۶۰۰۰/۱۴۵۰) به‌طور خودکار انتخاب می‌کند.
    """
    if not cp.bank_id or (not party_usd and not bank_usd):
        return
    bank_acc = get_bank_account(cp.bank)
    party_acc = get_party_account(cp.party_type)
    if not bank_acc or not party_acc:
        return
    if cp.payment_type == 'payment':
        lines = [
            {'account': party_acc, 'debit': party_usd, 'party_type': cp.party_type, 'party_id': cp.party_id},
            {'account': bank_acc, 'credit': bank_usd},
        ]
        diff = round(bank_usd - party_usd, 2)
    else:  # receipt
        lines = [
            {'account': bank_acc, 'debit': bank_usd},
            {'account': party_acc, 'credit': party_usd, 'party_type': cp.party_type, 'party_id': cp.party_id},
        ]
        diff = round(party_usd - bank_usd, 2)
    if diff:
        fx_acc = get_account('7000')
        if diff > 0:
            lines.append({'account': fx_acc, 'debit': diff})
        else:
            lines.append({'account': fx_acc, 'credit': -diff})
    post_journal_entry(cp.date, cp.j_year, cp.j_month, cp.j_day,
                        f'برد/رسید تبدیل ارزی #{cp.id}', lines, 'customer_payment', cp.id, created_by)


def post_customer_currency_exchange(ex, usd_diff, created_by=None):
    """
    تبدیل مانده یک مشتری بین دو ارز — بدون اثر بانکی. چون دفتر کل فقط دلار
    نگه می‌دارد، این عملیات فقط وقتی سند می‌سازد که نرخ تبدیل استفاده‌شده در
    این رکورد با نرخ رسمی سیستم فرق کند (usd_diff != 0): همان مابه‌التفاوت به
    مانده مشتری در ۱۲۰۰ اضافه/کم و مابه‌ازای آن سود/زیان تبدیل ارز (۷۰۰۰) ثبت
    می‌شود. اگر نرخ‌ها یکی باشند، این صرفاً جابجایی داخلی بین دو سبد ارزی همان
    مشتری است و هیچ اثر دلاری خالصی ندارد — سندی هم ساخته نمی‌شود.
    usd_diff: تغییر خالص در معادل دلاری مانده این مشتری (مثبت = مانده دریافتنی
    او افزایش یافته = سود تبدیل ارز برای ما).
    """
    if not usd_diff or abs(usd_diff) < 0.005:
        return
    ar_acc = get_account('1200')
    fx_acc = get_account('7000')
    if usd_diff > 0:
        lines = [
            {'account': ar_acc, 'debit': usd_diff, 'party_type': 'customer', 'party_id': ex.customer_id},
            {'account': fx_acc, 'credit': usd_diff},
        ]
    else:
        lines = [
            {'account': fx_acc, 'debit': -usd_diff},
            {'account': ar_acc, 'credit': -usd_diff, 'party_type': 'customer', 'party_id': ex.customer_id},
        ]
    post_journal_entry(ex.date, ex.j_year, ex.j_month, ex.j_day,
                        f'تبادله ارزی مشتری #{ex.id}', lines, 'customer_currency_exchange', ex.id, created_by)


def post_gl_opening_adjustment(party_type, party_id, party_name, account_code, diff_usd, created_by=None):
    """
    سند یک‌بارهٔ تعدیل افتتاحیه (migrate_gl_opening_balances.py آن را صدا می‌زند):
    مانده حساب کنترلی زیردفتر (۱۲۰۰ مشتری / ۲۱۰۰ فروشنده / ۱۴۵۰ قرضه) را با مانده
    واقعی محاسبه‌شدهٔ زیردفتر قدیمی (که تا امروز کاملاً خارج از دفتر کل جمع می‌شده،
    چون مسیرهای VendorPayment/CustomerPayment/CustomerTransfer/CustomerCurrencyExchange
    قبلاً هیچ سندی نمی‌ساختند) هم‌تراز می‌کند. طرف مقابل حساب ۳۹۵۰ است تا این
    مابه‌التفاوت شفاف و قابل‌ردیابی در گزارش‌ها بماند، نه پنهان در یک رقم موازنه‌کننده.
    idempotent است: قبل از فراخوانی، migrate_gl_opening_balances.py سند قبلی همین
    party_type/party_id را پاک و دوباره با مبلغ تازه می‌سازد (نه اضافه‌کردن مکرر).
    """
    if abs(diff_usd) < 0.005:
        return
    control_acc = get_account(account_code)
    equity_acc = get_account('3950')
    today = _date.today()
    jt = jdatetime.date.fromgregorian(date=today)
    if control_acc.normal_balance == 'debit':
        if diff_usd > 0:
            lines = [{'account': control_acc, 'debit': diff_usd, 'party_type': party_type, 'party_id': party_id},
                      {'account': equity_acc, 'credit': diff_usd}]
        else:
            lines = [{'account': equity_acc, 'debit': -diff_usd},
                      {'account': control_acc, 'credit': -diff_usd, 'party_type': party_type, 'party_id': party_id}]
    else:
        if diff_usd > 0:
            lines = [{'account': equity_acc, 'debit': diff_usd},
                      {'account': control_acc, 'credit': diff_usd, 'party_type': party_type, 'party_id': party_id}]
        else:
            lines = [{'account': control_acc, 'debit': -diff_usd, 'party_type': party_type, 'party_id': party_id},
                      {'account': equity_acc, 'credit': -diff_usd}]
    post_journal_entry(today, jt.year, jt.month, jt.day,
                        f'تعدیل افتتاحیهٔ دفتر کل — {party_name}', lines,
                        f'gl_opening_{party_type}', party_id, created_by)
