import calendar
import hashlib
import json
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation


TZ = timezone(timedelta(hours=8))
ACCOUNT_TYPES = ('现金', '储蓄卡', '信用支付', '第三方支付', '投资')
SCHEMA_VERSION = 7
UNASSIGNED_DIVISION = '__unassigned__'
TABLES = ('accounts', 'categories', 'rules', 'budgets', 'import_batches', 'transactions',
          'refunds', 'amortizations', 'fingerprint_aliases', 'import_templates', 'import_pending', 'rule_runs', 'settings',
          'divisions', 'transaction_sources', 'import_identities')
ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
_id_lock = threading.Lock()
_previous_id = 0


class Invalid(ValueError):
    pass


def new_id():
    global _previous_id
    with _id_lock:
        value = max(_previous_id + 1, (time.time_ns() // 1_000_000 << 80) | secrets.randbits(80))
        _previous_id = value
    chars = []
    for _ in range(26):
        chars.append(ALPHABET[value & 31])
        value >>= 5
    return ''.join(reversed(chars))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def choice(value, allowed, label):
    if value not in allowed:
        raise Invalid(f'{label}无效')
    return value


def clean(value, limit=250):
    value = str(value if value is not None else '').strip()
    if len(value) > limit:
        raise Invalid(f'文本最多 {limit} 个字符')
    return value


def required(value, label, limit=250):
    value = clean(value, limit)
    if not value:
        raise Invalid(f'请填写{label}')
    return value


def number(value, low=0, high=1200):
    try:
        parsed = int(str(value))
    except (ValueError, TypeError):
        raise Invalid('请输入整数') from None
    if not low <= parsed <= high:
        raise Invalid(f'请输入 {low} 至 {high} 之间的整数')
    return parsed


def cents(value, signed=False, zero=False):
    try:
        amount = Decimal(str(value).strip())
        if not amount.is_finite() or abs(amount) > Decimal('9999999999.99'):
            raise Invalid('金额超出范围')
        scaled = amount * 100
        if scaled != scaled.to_integral_value() or (not signed and scaled < 0) or (not zero and scaled == 0):
            raise Invalid('请输入有效金额，最多保留两位小数')
        return int(scaled)
    except (InvalidOperation, ValueError) as exc:
        if isinstance(exc, Invalid):
            raise
        raise Invalid('请输入有效金额') from None


def parse_day(value):
    try:
        result = date.fromisoformat(str(value))
        if not 1900 <= result.year <= 9998:
            raise ValueError
        return result
    except ValueError:
        raise Invalid('日期格式应为 YYYY-MM-DD') from None


def parse_time(value):
    if isinstance(value, datetime):
        dt = value
    else:
        raw = clean(value).replace('/', '-').replace('年', '-').replace('月', '-').replace('日', '')
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            match = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?', raw)
            if not match:
                raise Invalid('交易时间格式无效') from None
            try:
                dt = datetime(*(int(part or 0) for part in match.groups()))
            except ValueError:
                raise Invalid('交易时间格式无效') from None
    if not 1900 <= dt.year <= 9998:
        raise Invalid('交易时间超出范围')
    dt = dt if dt.tzinfo else dt.replace(tzinfo=TZ)
    return int(dt.timestamp()), int(dt.utcoffset().total_seconds()) // 60


def local_time(timestamp):
    return datetime.fromtimestamp(timestamp, TZ)


def today():
    return datetime.now(TZ).date()


def midnight(day):
    return int(datetime.combine(day, datetime.min.time(), TZ).timestamp())


def add_months(day, count):
    year, month = divmod(day.year * 12 + day.month - 1 + count, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def period(view, anchor, start=None, end=None):
    if view == 'custom':
        first, last = parse_day(start), parse_day(end)
        if last < first:
            raise Invalid('结束日期须晚于或等于开始日期')
        return first, last + timedelta(days=1)
    if view == 'day':
        return anchor, anchor + timedelta(days=1)
    if view == 'week':
        first = anchor - timedelta(days=anchor.weekday())
        return first, first + timedelta(days=7)
    if view == 'month':
        first = anchor.replace(day=1)
        return first, add_months(first, 1)
    if view == 'year':
        return anchor.replace(month=1, day=1), date(anchor.year + 1, 1, 1)
    raise Invalid('时间区间无效')


def fingerprint(platform, account, timestamp, amount, merchant, direction):
    data = json_text([platform, account, timestamp, amount, ' '.join(merchant.split()).casefold(), direction])
    return hashlib.sha256(data.encode()).hexdigest()


def schedule(total, months, custom=()):
    if custom:
        if len(custom) != months - 1 or any(value < 0 for value in custom) or sum(custom) > total:
            raise Invalid('手动分摊须填写前各月金额，合计不得超过交易金额')
        return [*custom, total - sum(custom)]
    each, remainder = divmod(total, months)
    return [each] * (months - 1) + [each + remainder]


def allocated(total, first, end, start, stop):
    """Allocate integer cents across a calendar span, putting extra cents on early days."""
    daily, remainder = divmod(total, (end - first).days)
    left = max(0, (start - first).days)
    right = min((end - first).days, (stop - first).days)
    if left >= right:
        return 0
    return daily * (right - left) + max(0, min(right, remainder) - left)
