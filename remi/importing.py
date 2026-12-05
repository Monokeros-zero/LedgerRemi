import csv
import hashlib
import io
import json
import math
import re
import zipfile
from collections import Counter
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import PurePath

from openpyxl import load_workbook

from .domain import Invalid, cents, choice, clean, fingerprint, json_text, local_time, new_id, parse_day, parse_time
from .ledger import defaults, get, need, one, refund, rows, save, transaction


ALIASES = {
    'occurred_at': ('交易时间', '记录时间', '付款时间', '交易创建时间', '记账时间', '账单时间', '入账时间', '交易日期', '支付时间', '创建时间', '消费时间', '时间', '日期'),
    'amount': ('金额', '交易金额', '交易金额(元)', '金额(元)', '支出金额', '原始金额', '消费金额', '付款金额', '账单金额'),
    'direction': ('收/支', '收支类型', '收支', '收支方向', '交易方向', '支付类型', '交易类型', '类型'),
    'merchant': ('交易对方', '对方名称', '商户名称', '商户', '对方', '交易商户'),
    'description': ('商品', '商品名称', '商品说明', '交易说明', '交易名称', '消费说明', '摘要'),
    'note': ('备注', '说明', '备注说明'),
    'platform_id': ('交易单号', '交易订单号', '交易流水号', '支付宝交易号', '订单号', '交易号'),
    'merchant_id': ('商户单号', '商家订单号', '商户订单号', '商家单号'),
    'category': ('交易分类', '消费分类', '分类', '类目', '账单分类'),
    'transaction_type': ('交易类型', '交易性质', '业务类型', '类型'),
    'state': ('当前状态', '交易状态', '订单状态', '状态'),
    'payment_method': ('支付方式', '付款方式', '收/付款方式', '收付款方式', '收/付方式', '扣款方式'),
    'source_account': ('账户', '支付账户', '原始账户', '资金账户', '原账本账户'),
    'counterparty_account': ('对方账号', '对方账户', '交易对方账号'),
    'source_channel': ('来源', '交易来源', '交易来源地', '来源渠道'),
    'tags': ('标签', '账单标签'),
}
FIELD_LABELS = {
    'occurred_at': '交易时间', 'amount': '金额', 'direction': '收支方向', 'merchant': '商户 / 对方',
    'description': '商品 / 交易说明', 'note': '备注', 'platform_id': '平台交易号', 'merchant_id': '商户单号',
    'category': '原始分类', 'transaction_type': '交易类型', 'state': '平台交易状态', 'payment_method': '支付方式',
    'source_account': '原始账户', 'counterparty_account': '对方账号', 'source_channel': '账单来源', 'tags': '原始标签',
}
PLATFORMS = {'wechat': '微信支付', 'alipay': '支付宝', 'jd': '京东白条'}
BUILTIN_ACCOUNTS = {'wechat': 'account-1', 'alipay': 'account-2', 'jd': 'account-3'}
CATEGORY_NAMES = {'餐饮美食':'餐饮','交通出行':'交通','日用百货':'日用','家居家装':'日用','住房物业':'住房',
                  '充值缴费':'通讯','医疗健康':'医疗','教育培训':'文教','文化休闲':'娱乐','运动户外':'娱乐',
                  '服饰装扮':'服饰','人情往来':'社交','数码电器':'数码','酒店旅游':'旅行','生活服务':'服务'}
MONEY = r'([+-]?\d+(?:\.\d+)?)'


def header(value):
    return re.sub(r'\s+', '', str(value or '').strip('\ufeff')).replace('（', '(').replace('）', ')').replace('／', '/')


def labels(columns):
    return [header(item) for item in columns]


def indices(columns):
    return {field: next((columns.index(name) for name in names if name in columns), None) for field, names in ALIASES.items()}


def original_cell(value):
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def detail_cells(columns, values, mapping):
    by_column = {}
    for field, index in mapping.items():
        if field in FIELD_LABELS and index is not None:
            by_column.setdefault(index, []).append(field)
    mapped, unmatched = [], []
    for index, value in enumerate(values):
        cell = {'column': index + 1, 'header': columns[index], 'value': original_cell(value)}
        if index in by_column:
            mapped.append({**cell, 'fields': sorted(by_column[index])})
        else:
            unmatched.append(cell)
    return mapped, unmatched


def read_file(filename, content):
    suffix = PurePath(filename).suffix.lower()
    if suffix == '.xlsx':
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 32 * 1024 * 1024:
                    raise Invalid('Excel 解压后超过 32 MB')
            document = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
            try:
                sheet = document.worksheets[0]
                sheet.reset_dimensions()
                result = []
                for line, row in enumerate(sheet.iter_rows(values_only=True), 1):
                    if line > 20000:
                        raise Invalid('每批最多导入 20,000 行')
                    width = next((index for index in range(len(row), 0, -1) if row[index-1] is not None), 0)
                    if width > 512:
                        raise Invalid('Excel 每行最多导入 512 列')
                    if width:
                        result.append((line, list(row[:width])))
                return 'Excel', result
            finally:
                document.close()
        except Invalid:
            raise
        except (ValueError, KeyError, TypeError, IndexError, zipfile.BadZipFile, SyntaxError, OSError) as exc:
            raise Invalid('无法读取 Excel 工作簿') from exc
    if suffix not in ('.csv', '.tsv'):
        raise Invalid('请选择 CSV、TSV 或 Excel (.xlsx) 文件')
    for encoding in ('utf-8-sig', 'gb18030'):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise Invalid('文件须使用 UTF-8 或 GB18030 编码')
    preview = text.splitlines()[:50]
    delimiter = max((',', '\t', ';'), key=lambda mark: sum(line.count(mark) >= 2 for line in preview))
    if suffix == '.tsv':
        delimiter = '\t'
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter)
    raw = []
    try:
        while True:
            line = reader.line_num + 1
            raw.append((line, next(reader)))
            if len(raw) > 20000:
                raise Invalid('每批最多导入 20,000 行')
    except StopIteration:
        return encoding, raw
    except csv.Error as exc:
        raise Invalid(f'CSV 第 {reader.line_num} 行格式无效') from exc


def recognize(db, raw, filename, encoding, forced_line=None, custom=False):
    candidates = [(line, labels(values)) for line, values in raw[:80] if any(header(value) for value in values)]
    best = None
    templates = {tuple(json.loads(item['headers'])): item for item in rows(db, 'SELECT * FROM import_templates')}
    for line, columns in candidates:
        if forced_line and line != forced_line:
            continue
        mapping = indices(columns)
        score = sum(item is not None for item in mapping.values())
        context = f'{filename} ' + ' '.join(' '.join(values) for _, values in candidates if _ < line)
        platform = None
        template = templates.get(tuple(columns))
        if mapping['amount'] is not None and mapping['occurred_at'] is not None:
            if '交易订单号' in columns or any(key in context for key in ('京东白条', '京东金融', '京东账单', '白条账单')):
                platform = 'jd'
            elif ('收/支' in columns and ('交易单号' in columns or '当前状态' in columns)) or '微信支付' in context:
                platform = 'wechat'
            elif ('支付宝' in context or (encoding == 'gb18030' and '收支类型' in columns)
                  or {'记录时间', '收支类型', '账户', '来源'}.issubset(columns)):
                platform = 'alipay'
        if not custom and template and not platform:
            platform = template['name']
            mapping = json.loads(template['mapping'])
        candidate = (score + (20 if platform else 0), line, columns, platform, mapping)
        if best is None or candidate[0] > best[0]:
            best = candidate
    if best is None:
        raise Invalid('文件中找不到表头，请检查表头行号')
    _, line, columns, platform, mapping = best
    return line, columns, platform, mapping


def monetary(raw, state, platform):
    normalized = str(raw or '').strip().replace('¥', '').replace('￥', '').replace(',', '').replace('元', '').replace(' ', '')
    found = re.findall(MONEY, normalized)
    if not found:
        raise Invalid('无法提取原始金额')
    if len(found) > 1 and not any(marker in normalized for marker in ('已退款', '已退', '退款')):
        raise Invalid('金额列包含多段未识别数值')
    original = cents(found[0], signed=True)
    full = '全额退款' in normalized or '全额退款' in state or state in ('已退款','退款成功') and platform == 'wechat'
    returned = cents(found[1], zero=True) if len(found) > 1 else abs(original) if full else 0
    if not returned and ('部分退款' in state or '已退款' in state):
        found_state = re.search(r'已(?:部分|退款)?退款?[:：]?[¥￥]?' + MONEY, state)
        if found_state:
            returned = cents(found_state.group(1), zero=True)
    if returned > abs(original):
        raise Invalid('已退款金额高于原金额')
    return original, returned


def extract(values, columns, mapping, filename, line, platform, db, account_id, fallback_direction):
    def value(field):
        index = mapping.get(field)
        return values[index] if isinstance(index, int) and 0 <= index < len(values) else None

    def string(field):
        cell = value(field)
        text = str(cell if cell is not None else '').strip()
        if field in ('note', 'merchant', 'description'):
            return text[:1500] if field == 'note' else text[:250]
        return clean(text)

    state = string('state')
    raw_amount = string('amount')
    amount, returned = monetary(raw_amount, state, platform)
    direction_text = string('direction')
    note = string('note')
    merchant = string('merchant')
    description = value('description')
    description_index = mapping.get('description')
    if not merchant and description is not None and header(columns[description_index]) in (
        '商品名称', '商品说明', '交易说明', '交易名称',
    ):
        merchant = string('description')
    original_category = string('category') or string('transaction_type')
    raw_direction = direction_text.lower()
    exclude = any(marker in direction_text for marker in ('不计收支','转账','还款','退款','余额宝自动转入','充值','提现'))
    exclude = exclude or any(marker in original_category for marker in ('信用卡还款','白条还款','转账','余额宝自动转入'))
    exclude = exclude or any(marker in state for marker in ('已关闭','已撤销','支付失败','交易关闭'))
    if platform == 'jd' and any(marker in f'{note} {description or ""}' for marker in ('白条还款', '白条退款')):
        exclude = True
    if raw_direction in ('收入','入','收','income','credit','+','收款') or '入账' in direction_text:
        direction = 'income'
    elif raw_direction in ('支出','出','支','expense','debit','-','付款','消费'):
        direction = 'expense'
    elif exclude:
        direction = 'income' if '退款' in direction_text or amount < 0 and platform == 'jd' else 'expense'
    elif fallback_direction:
        direction = fallback_direction
    elif platform == 'jd' and not direction_text:
        direction = 'income' if amount < 0 else 'expense'
        exclude = amount < 0
    elif amount < 0 or direction_text in ('/', '-', '其他'):
        direction = 'expense'
        exclude = direction_text in ('/', '-', '其他')
    elif platform in PLATFORMS and direction_text in ('商户消费', '消费购物', '购物消费'):
        direction = 'expense'
    else:
        raise Invalid(f'无法识别收支方向 {direction_text or "（空）"}')
    timestamp, offset = parse_time(value('occurred_at'))
    source_category = (one(db, 'SELECT id FROM categories WHERE name=? AND direction=? ORDER BY parent_id IS NOT NULL LIMIT 1',
                           (CATEGORY_NAMES.get(original_category, original_category), direction)) or {}).get('id') if original_category else None
    preset = defaults(db, direction, merchant, fallback_category=source_category)
    pid = string('platform_id')
    mid = string('merchant_id')
    mapped, unmatched = detail_cells(columns, values, mapping)
    return {'occurred_at': timestamp, 'timezone_offset': offset, 'direction': direction, 'amount': abs(amount),
            'status': 'excluded' if exclude else 'actual', 'merchant': merchant, 'note': note, 'account_id': account_id,
            'category_id': preset['category_id'], 'division': preset['division'], 'months': preset['months'],
            'platform': platform, 'platform_id': pid, 'merchant_id': mid, 'source_line': line, 'source_file': filename,
            'raw_amount': raw_amount, 'original_category': original_category, 'returned': returned if not exclude and direction == 'expense' else 0,
            'fingerprint': fingerprint(platform, account_id, timestamp, abs(amount), merchant, direction),
            'source_rows': [{'platform': platform, 'source_file': filename, 'source_line': line,
                             'mapped_fields': mapped, 'unmatched_info': unmatched}]}


def exact_match(db, record):
    alias = get(db, 'fingerprint_aliases', alias_key(record))
    if alias:
        return alias['transaction_id']
    if record['platform_id'] or record['merchant_id']:
        for identifier in ('platform_id', 'merchant_id'):
            if not record[identifier]:
                continue
            same = one(db, f'''SELECT id FROM transactions WHERE platform=? AND account_id=? AND {identifier}=?
                            AND (?<>'jd' OR (direction=? AND amount=? AND occurred_at=?)) ORDER BY created_seq LIMIT 1''',
                       (record['platform'], record['account_id'], record[identifier], record['platform'],
                        record['direction'], record['amount'], record['occurred_at']))
            if same:
                return same['id']
        same = one(db, "SELECT id FROM transactions WHERE fingerprint=? AND platform_id='' AND merchant_id='' ORDER BY created_seq LIMIT 1",
                   (record['fingerprint'],))
    else:
        same = one(db, 'SELECT id FROM transactions WHERE fingerprint=? ORDER BY created_seq LIMIT 1', (record['fingerprint'],))
    return same['id'] if same else None


def alias_key(record):
    if not (record['platform_id'] or record['merchant_id']):
        return record['fingerprint']
    return json_text([record['fingerprint'], record['platform_id'], record['merchant_id']])


def candidates(db, record):
    tolerance = max(1, min(100, record['amount'] // 100))
    return rows(db, '''SELECT id,merchant,amount,occurred_at,platform,note,account_id FROM transactions
                    WHERE occurred_at BETWEEN ? AND ? AND amount BETWEEN ? AND ? AND direction=?
                    AND status=? AND deleted=0 AND merged_into IS NULL AND adjustment=0 AND disposal_for IS NULL
                    AND NOT (platform=? AND ((platform_id<>'' AND ?<>'' AND platform_id<>?) OR
                    (merchant_id<>'' AND ?<>'' AND merchant_id<>?) OR (?='jd' AND platform_id<>'' AND occurred_at<>?)))
                    ORDER BY abs(occurred_at-?),abs(amount-?),id LIMIT 8''',
                (record['occurred_at']-300, record['occurred_at']+300, record['amount']-tolerance,
                 record['amount']+tolerance, record['direction'], record['status'], record['platform'],
                 record['platform_id'], record['platform_id'], record['merchant_id'], record['merchant_id'], record['platform'],
                 record['occurred_at'], record['occurred_at'], record['amount']))


def in_batch_keys(record):
    platform, account_id = record['platform'], record['account_id']
    keys = [(platform, account_id, key, record[key]) for key in ('platform_id', 'merchant_id') if record[key]]
    if platform == 'jd':
        keys = [(*key, record['direction'], record['occurred_at'], record['amount']) for key in keys]
    return keys or [(record['fingerprint'],)]


def pending_records(db):
    result = {}
    for entry in rows(db, 'SELECT id,payload FROM import_pending WHERE resolution IS NULL ORDER BY created_seq'):
        entry['payload'] = json.loads(entry['payload'])
        for key in in_batch_keys(entry['payload']):
            result.setdefault(key, entry)
    return result


def preview(db, filename, binary, data):
    filename = PurePath(filename.replace('\\','/')).name
    encoding, raw = read_file(filename, binary)
    forced_line = data.get('header_line')
    try:
        forced_line = int(forced_line) if forced_line else None
    except (TypeError, ValueError):
        raise Invalid('表头行号无效') from None
    line, header_signature, platform, mapping = recognize(db, raw, filename, encoding, forced_line,
                                                          bool(data.get('mapping') or data.get('custom')))
    raw_header = next(values for row_line, values in raw if row_line == line)
    columns = [str(value) if value is not None else '' for value in raw_header]
    data_rows = []
    for row_line, values in raw:
        if row_line <= line:
            continue
        populated = [value for value in values if value is not None and str(value).strip()]
        if not populated or (len(populated) == 1 and str(populated[0]).strip().startswith(('---','共计','合计','总计','温馨提示','注：'))):
            continue
        data_rows.append((row_line, values))
    width = max(len(columns), max((len(values) for _, values in data_rows), default=0))
    columns.extend([''] * (width - len(columns)))
    builtin = platform if platform in PLATFORMS else None
    meta = {'filename': filename, 'encoding': encoding, 'header_line': line, 'headers': columns,
            'fields': [{'key': key, 'label': label} for key, label in FIELD_LABELS.items()],
            'sample_rows': [{'line': row_line, 'cells': [original_cell(value) for value in values]}
                            for row_line, values in data_rows[:5]],
            'builtin_label': PLATFORMS.get(builtin), 'mapping': mapping}
    if 'mapping' in data:
        mapping = data['mapping']
        if not isinstance(mapping, dict) or any(key not in FIELD_LABELS or type(index) is not int or not 0 <= index < width
                                               for key, index in mapping.items()):
            raise Invalid('列映射无效')
        platform = builtin or clean(data.get('platform'), 40) or '自定义'
        if not builtin and (platform in PLATFORMS or platform in ('manual', 'system')):
            raise Invalid('请使用独立的自定义平台名称')
    elif not platform or data.get('custom'):
        return {**meta, 'needs_mapping': True}, []
    fallback = data.get('default_direction') or mapping.get('_default_direction') or None
    if fallback:
        choice(fallback, ('expense','income'), '默认方向')
    if mapping.get('amount') is None or mapping.get('occurred_at') is None or (mapping.get('direction') is None and not fallback and platform != 'jd'):
        raise Invalid('请映射时间、金额，并选择方向列或默认方向')
    account_id = data.get('account_id') or BUILTIN_ACCOUNTS.get(platform) or 'account-0'
    need(db, 'accounts', account_id, '账户')
    start = parse_day(data['start']) if data.get('start') else None
    end = parse_day(data['end']) if data.get('end') else None
    if start and end and start > end:
        raise Invalid('导入日期范围无效')
    items = []
    seen = set(pending_records(db))
    errors = []
    outside = 0
    for row_line, values in data_rows:
        try:
            record = extract(values, columns, mapping, filename, row_line, platform, db, account_id, fallback)
        except Invalid as exc:
            errors.append({'line': row_line, 'error': str(exc)})
            continue
        day = local_time(record['occurred_at']).date()
        if (start and day < start) or (end and day > end):
            outside += 1
            continue
        keys = in_batch_keys(record)
        existing = exact_match(db, record)
        options = [] if existing or any(key in seen for key in keys) else candidates(db, record)
        result = 'duplicate' if existing or any(key in seen for key in keys) else 'pending' if options else 'new'
        items.append({'record': record, 'result': result, 'candidates': options})
        seen.update(keys)
    counts = Counter(item['result'] for item in items)
    samples = [{**item, 'record': {key: value for key, value in item['record'].items() if key != 'source_rows'}} for item in items[:12]]
    return {**meta, 'mapping': mapping, 'platform': platform, 'platform_label': PLATFORMS.get(platform, platform), 'account_id': account_id,
            'counts': {key: counts[key] for key in ('new', 'duplicate', 'pending')}, 'error_count': len(errors),
            'errors': errors[:100], 'outside': outside, 'samples': samples,
            'template': {'name': platform, 'headers': header_signature, 'mapping': {**mapping, '_default_direction': fallback}}
            if data.get('save_template') and platform not in PLATFORMS else None}, items


def insert_record(db, batch_id, record):
    source = {key: record[key] for key in ('platform','platform_id','merchant_id','source_file','source_line','raw_amount','original_category','fingerprint','timezone_offset')}
    occurred = datetime.fromtimestamp(record['occurred_at'], local_time(record['occurred_at']).tzinfo)
    values = {**record, 'amount': str(Decimal(record['amount']).scaleb(-2)), 'occurred_at': occurred}
    record_id = transaction(db, values, provenance={**source, 'batch_id': batch_id})
    if record['returned']:
        refund(db, record_id, record['returned'], record['occurred_at'], '平台账单已退款')
    return record_id


def source_key(source):
    return json_text([source['platform'], source['mapped_fields'], source['unmatched_info']])


def save_source_rows(db, record_id, batch_id, record):
    added = 0
    for source in record.get('source_rows', []):
        detail_id = hashlib.sha256(json_text([record_id, source_key(source)]).encode()).hexdigest()
        if get(db, 'transaction_sources', detail_id):
            continue
        save(db, 'transaction_sources', detail_id, {
            'transaction_id': record_id, 'batch_id': source.get('batch_id', batch_id),
            'platform': source['platform'], 'source_file': source['source_file'], 'source_line': source['source_line'],
            'mapped_fields': json_text(source['mapped_fields']), 'unmatched_info': json_text(source['unmatched_info']),
        })
        added += 1
    return added


def decoded_source(row):
    return {**row, 'mapped_fields': json.loads(row['mapped_fields']), 'unmatched_info': json.loads(row['unmatched_info'])}


def transaction_sources(db, record_id):
    need(db, 'transactions', record_id, '交易')
    details = rows(db, '''WITH RECURSIVE linked(id) AS (SELECT ? UNION ALL
                         SELECT t.id FROM transactions t JOIN linked l ON t.merged_into=l.id)
                         SELECT s.* FROM transaction_sources s JOIN linked l ON l.id=s.transaction_id
                         ORDER BY s.created_seq''', (record_id,))
    return [decoded_source(row) for row in details]


def apply_platform_refund(db, record_id, record):
    if not record['returned']:
        return
    original = get(db, 'transactions', record_id)
    while original and original['merged_into']:
        original = get(db, 'transactions', original['merged_into'])
    if not original or original['deleted'] or original['direction'] != 'expense' or original['status'] != 'actual':
        return
    already = db.execute('SELECT coalesce(sum(amount),0) FROM refunds WHERE transaction_id=? AND deleted=0', (original['id'],)).fetchone()[0]
    delta = record['returned'] - already
    if delta > 0:
        refund(db, original['id'], delta, max(record['occurred_at'], original['occurred_at']), '平台账单累计已退款')


def commit(db, meta, items):
    report = {'platform': meta['platform'], 'account_id': meta['account_id'], 'filename': meta['filename'], 'new': 0,
              'duplicate': 0, 'enriched': 0, 'pending': 0, 'errors': meta['error_count'], 'outside': meta['outside'], 'error_details': meta['errors']}
    batch_id = save(db, 'import_batches', new_id(), {'platform': meta['platform'], 'source_file': meta['filename'], 'report': '{}'})
    unresolved = pending_records(db)
    for item in items:
        record = item['record']
        keys = in_batch_keys(record)
        matching = exact_match(db, record)
        pending = next((unresolved[key] for key in keys if key in unresolved), None)
        if matching:
            report['duplicate'] += 1
            if save_source_rows(db, matching, batch_id, record):
                report['enriched'] += 1
            original = get(db, 'transactions', matching)
            if original['platform'] == record['platform'] and original['fingerprint'] == record['fingerprint']:
                identifiers = {key: record[key] for key in ('platform_id', 'merchant_id') if record[key] and not original[key]}
                if identifiers:
                    save(db, 'transactions', matching, identifiers)
            try:
                apply_platform_refund(db, matching, record)
            except Invalid as exc:
                report['errors'] += 1
                report['error_details'].append({'line': record['source_line'], 'error': str(exc)})
            continue
        if pending:
            report['duplicate'] += 1
            previous = pending['payload']
            sources = previous.setdefault('source_rows', [])
            known = {source_key(source) for source in sources}
            additions = [{**source, 'batch_id': batch_id} for source in record['source_rows'] if source_key(source) not in known]
            if additions:
                sources.extend(additions)
                previous['returned'] = max(previous['returned'], record['returned'])
                save(db, 'import_pending', pending['id'], {'payload': json_text(previous)})
                report['enriched'] += 1
            continue
        options = candidates(db, record)
        if options:
            record = {**record, 'source_rows': list(record['source_rows'])}
            pending_id = save(db, 'import_pending', new_id(), {'batch_id': batch_id, 'payload': json_text(record), 'candidates': json_text(options)})
            pending = {'id': pending_id, 'payload': record}
            for key in keys:
                unresolved[key] = pending
            report['pending'] += 1
        else:
            record_id = insert_record(db, batch_id, record)
            save_source_rows(db, record_id, batch_id, record)
            report['new'] += 1
    if meta.get('template'):
        template = meta['template']
        existing = one(db, 'SELECT id FROM import_templates WHERE name=?', (template['name'],))
        save(db, 'import_templates', existing['id'] if existing else new_id(), {'name': template['name'],
             'headers': json_text(template['headers']), 'mapping': json_text(template['mapping'])})
    save(db, 'import_batches', batch_id, {'report': json_text(report)})
    return {'id': batch_id, **report}


def resolve(db, pending_id, data):
    item = need(db, 'import_pending', pending_id, '待确认流水')
    if item['resolution']:
        raise Invalid('这条流水已确认')
    record = json.loads(item['payload'])
    decision = choice(data.get('decision'), ('same','distinct'), '确认结果')
    if decision == 'same':
        record_id = data.get('transaction_id')
        if record_id not in {candidate['id'] for candidate in json.loads(item['candidates'])}:
            raise Invalid('请从疑似匹配记录中选择')
        existing = get(db, 'transactions', record_id)
        while existing and existing['merged_into']:
            existing = get(db, 'transactions', existing['merged_into'])
        if not existing or existing['deleted']:
            raise Invalid('所选记录已删除，请重新检查流水')
        record_id = existing['id']
        apply_platform_refund(db, record_id, record)
    else:
        record_id = exact_match(db, record) or insert_record(db, item['batch_id'], record)
    save_source_rows(db, record_id, item['batch_id'], record)
    save(db, 'fingerprint_aliases', alias_key(record), {'transaction_id': record_id})
    save(db, 'import_pending', pending_id, {'resolution': decision, 'transaction_id': record_id})
    return record_id
