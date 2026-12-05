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

from .domain import Invalid, cents, choice, clean, fingerprint, json_text, local_time, new_id, number, parse_day, parse_time
from .ledger import (RULE_IMPORT_FIELDS, defaults, division_id, get, legacy_import_rule, merchant_matches,
                     need, one, refund, rows, rule, save, transaction)


ALIASES = {
    'occurred_at': ('交易时间', '记录时间', '付款时间', '交易创建时间', '记账时间', '账单时间', '入账时间', '交易日期', '支付时间', '创建时间', '消费时间', '时间', '日期'),
    'amount': ('金额', '交易金额', '交易金额(元)', '金额(元)', '支出金额', '原始金额', '消费金额', '付款金额', '账单金额'),
    'direction': ('收/支', '收支类型', '收支', '收支方向', '交易方向', '支付类型', '交易类型', '类型'),
    'source_division': ('原始划分', '划分'),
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
    'occurred_at': '交易时间', 'amount': '金额', 'direction': '收支方向', 'source_division': '原始划分', 'merchant': '商户 / 对方',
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
PREVIEW_MAPPING_FIELDS = ('original_direction', 'original_division')
PREVIEW_PAGE_SIZE = 25
CANDIDATE_FIELDS = ('id', 'merchant', 'amount', 'occurred_at', 'platform', 'note', 'account_id', 'direction', 'status',
                    'category_id', 'division', 'modified_seq')
IDENTITY_FIELDS = ('platform', 'account_id', 'platform_id', 'merchant_id', 'occurred_at', 'amount', 'direction')


def save_account_mappings(db, account_id, mappings):
    need(db, 'accounts', account_id, '入账账户')
    if not isinstance(mappings, list):
        raise Invalid('导入映射必须是规则列表')
    proposed = []
    seen = set()
    for mapping in mappings:
        if not isinstance(mapping, dict):
            raise Invalid('导入映射规则无效')
        normalized = legacy_import_rule(account_id, mapping)
        key = (normalized['pattern'].casefold(), tuple(sorted(normalized['import_conditions'].items())))
        if key in seen:
            raise Invalid('同一账户存在条件相同的映射规则')
        seen.add(key)
        proposed.append(normalized)
    for existing in rows(db, 'SELECT id FROM rules WHERE deleted=0 AND import_only=1 AND account_id=?', (account_id,)):
        save(db, 'rules', existing['id'], {'deleted': 1})
    for data in proposed:
        rule(db, data)
    return mappings


def account_import_rules(db, account_id):
    result = [{**item, 'import_conditions': json.loads(item['import_conditions'])} for item in rows(
        db, """SELECT * FROM rules WHERE deleted=0 AND import_only=1 AND (account_id IS NULL OR account_id=?)""", (account_id,)
    )]
    return sorted(result, key=lambda item: (item['account_id'] is None,
                    -len(item['import_conditions']) - bool(item['pattern']), -item['priority'], item['created_seq'], item['id']))


def matches_import_mapping(item, original):
    return (all(original.get(key) == value for key, value in item['import_conditions'].items())
            and merchant_matches(item, original['original_merchant']))


def import_mapping(rules, original):
    result = {}
    for item in rules:
        if matches_import_mapping(item, original):
            for key in ('category_id', 'division', 'months'):
                if item[key] is not None:
                    result.setdefault(key, item[key])
            if item['clear_division']:
                result.setdefault('division', None)
            if item['import_direction']:
                result.setdefault('direction', item['import_direction'])
    return result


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


def source_direction(platform, text, amount, exclude, fallback):
    value = text.lower()
    if value in ('收入','入','收','income','credit','+','收款') or '入账' in text:
        return 'income', exclude
    if value in ('支出','出','支','expense','debit','-','付款','消费'):
        return 'expense', exclude
    if exclude:
        return ('income' if '退款' in text or amount < 0 and platform == 'jd' else 'expense'), True
    if fallback:
        return fallback, False
    if platform == 'jd' and not text:
        return ('income' if amount < 0 else 'expense'), amount < 0
    if amount < 0 or text in ('/', '-', '其他'):
        return 'expense', text in ('/', '-', '其他')
    if platform in PLATFORMS and text in ('商户消费', '消费购物', '购物消费'):
        return 'expense', False
    return None, False


def extract(values, columns, mapping, filename, line, platform, db, account_id, fallback_direction, account_rules):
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
    original = {'original_category': original_category, 'original_direction': direction_text,
                'original_division': string('source_division'), 'original_merchant': merchant}
    mapped_direction = import_mapping(account_rules, original).get('direction')
    exclude = any(marker in direction_text for marker in ('不计收支','转账','还款','退款','余额宝自动转入','充值','提现'))
    exclude = exclude or any(marker in original_category for marker in ('信用卡还款','白条还款','转账','余额宝自动转入'))
    failed = any(marker in state for marker in ('已关闭','已撤销','支付失败','交易关闭'))
    exclude = exclude or failed
    if platform == 'jd' and any(marker in f'{note} {description or ""}' for marker in ('白条还款', '白条退款')):
        exclude = True
    direction, exclude = source_direction(platform, direction_text, amount, exclude, fallback_direction)
    identity_direction = direction or direction_text.casefold()
    if mapped_direction == 'excluded':
        direction, exclude = direction or 'expense', True
    elif mapped_direction in ('expense', 'income'):
        direction, exclude = mapped_direction, failed
    if direction is None:
        raise Invalid(f'无法识别收支方向 {direction_text or "（空）"}')
    mapped = import_mapping(account_rules, {**original, 'match_direction': direction})
    timestamp, offset = parse_time(value('occurred_at'))
    source_category = (one(db, 'SELECT id FROM categories WHERE name=? AND direction=? ORDER BY parent_id IS NOT NULL LIMIT 1',
                           (CATEGORY_NAMES.get(original_category, original_category), direction)) or {}).get('id') if original_category else None
    if 'category_id' in mapped and need(db, 'categories', mapped['category_id'], '匹配分类')['direction'] != direction:
        raise Invalid('规则匹配的分类与流水收支方向不一致')
    preset = defaults(db, direction, merchant, category_id=mapped.get('category_id'),
                      fallback_category=source_category, account_id=account_id)
    pid = string('platform_id')
    mid = string('merchant_id')
    mapped_cells, unmatched = detail_cells(columns, values, mapping)
    record = {'occurred_at': timestamp, 'timezone_offset': offset, 'direction': direction, 'amount': abs(amount),
            'status': 'excluded' if exclude else 'actual', 'merchant': merchant, 'note': note, 'account_id': account_id,
            'category_id': preset['category_id'], 'division': mapped.get('division', preset['division']), 'months': mapped.get('months', preset['months']),
            'platform': platform, 'platform_id': pid, 'merchant_id': mid, 'source_line': line, 'source_file': filename,
            'raw_amount': raw_amount, **original, 'returned': returned if not exclude and direction == 'expense' else 0,
            'identity_direction': identity_direction,
            'fingerprint': fingerprint(platform, account_id, timestamp, abs(amount), merchant, identity_direction)}
    record['source_rows'] = [{'platform': platform, 'source_file': filename, 'source_line': line,
                              'mapped_fields': mapped_cells, 'unmatched_info': unmatched,
                              'identity': import_identity(record)}]
    return record


def import_identity(record):
    identity = {key: record[key] for key in IDENTITY_FIELDS}
    direction = record.get('identity_direction')
    if direction in ('expense', 'income'):
        identity['direction'] = direction
    return identity


def has_order(record):
    return bool(record['platform_id'] or record['merchant_id'])


def identity_tuple(record):
    identity = import_identity(record)
    return identity['occurred_at'], identity['amount'], identity['direction']


def save_import_identity(db, record_id, identity):
    key = hashlib.sha256(json_text([record_id, *(identity[field] for field in IDENTITY_FIELDS)]).encode()).hexdigest()
    save(db, 'import_identities', key, {**identity, 'transaction_id': record_id})


def backfill_import_identities(db):
    origins = {}
    for transaction in rows(db, '''SELECT t.*, o.changes AS original_changes FROM transactions t
                                   LEFT JOIN operations o ON o.seq=t.created_seq WHERE t.fingerprint IS NOT NULL'''):
        original = json.loads(transaction['original_changes'])['after'] if transaction['original_changes'] else transaction
        identity = import_identity({**transaction, **original})
        origins[transaction['id']] = identity
        save_import_identity(db, transaction['id'], identity)
    for source in rows(db, '''SELECT s.*, b.report FROM transaction_sources s
                              JOIN import_batches b ON b.id=s.batch_id'''):
        cells = {field: cell['value'] for cell in json.loads(source['mapped_fields']) for field in cell['fields']}
        origin = origins.get(source['transaction_id'], {})
        account = json.loads(source['report']).get('account_id') or origin.get('account_id')
        if not account or not get(db, 'accounts', account):
            continue
        try:
            timestamp, _ = parse_time(cells.get('occurred_at'))
            amount, _ = monetary(cells.get('amount'), clean(cells.get('state')), source['platform'])
        except Invalid:
            continue
        direction, _ = source_direction(source['platform'], clean(cells.get('direction')), amount, False,
                                        origin.get('direction'))
        if direction:
            save_import_identity(db, source['transaction_id'], {
                'platform': source['platform'], 'account_id': account, 'platform_id': clean(cells.get('platform_id')),
                'merchant_id': clean(cells.get('merchant_id')), 'occurred_at': timestamp, 'amount': abs(amount),
                'direction': direction,
            })


def first_unclaimed(db, sql, parameters, claimed):
    return next((row['id'] for row in db.execute(sql, parameters) if row['id'] not in claimed), None)


def exact_match(db, record, claimed=()):
    alias = get(db, 'fingerprint_aliases', alias_key(record))
    if alias:
        return alias['transaction_id']
    if has_order(record):
        for identifier in ('platform_id', 'merchant_id'):
            if not record[identifier]:
                continue
            same = one(db, f'''SELECT transaction_id AS id FROM import_identities
                               WHERE platform=? AND account_id=? AND {identifier}=?
                               AND (platform<>'jd' OR (occurred_at,amount,direction)=(?,?,?))
                               ORDER BY created_seq LIMIT 1''',
                       (record['platform'], record['account_id'], record[identifier], *identity_tuple(record)))
            if same:
                return same['id']
    fingerprint_scope = '''AND platform_id='' AND merchant_id='' AND NOT EXISTS (
        SELECT 1 FROM import_identities known WHERE known.transaction_id=transactions.id
        AND (known.platform_id<>'' OR known.merchant_id<>''))''' if has_order(record) else ''
    claimed = claimed if has_order(record) else ()
    same = first_unclaimed(db, f'''SELECT id FROM transactions WHERE fingerprint=? {fingerprint_scope}
                                 ORDER BY created_seq''', (record['fingerprint'],), claimed)
    if same:
        return same
    same = first_unclaimed(db, '''SELECT i.transaction_id AS id FROM import_identities i JOIN transactions t ON t.id=i.transaction_id
                                  WHERE (i.occurred_at,i.amount,i.direction)=(?,?,?) AND t.deleted=0
                                  AND (NOT ? OR NOT EXISTS (SELECT 1 FROM import_identities known
                                      WHERE known.transaction_id=i.transaction_id AND (known.platform_id<>'' OR known.merchant_id<>'')))
                                  ORDER BY i.created_seq''', (*identity_tuple(record), has_order(record)), claimed)
    if same:
        return same
    return first_unclaimed(db, '''SELECT t.id FROM transactions t WHERE (t.occurred_at,t.amount,t.direction)=(?,?,?)
                                  AND t.platform='manual' AND t.status='actual' AND t.deleted=0 AND t.merged_into IS NULL
                                  AND t.adjustment=0 AND t.disposal_for IS NULL
                                  AND NOT EXISTS (SELECT 1 FROM import_identities i WHERE i.transaction_id=t.id)
                                  ORDER BY t.created_seq''', identity_tuple(record), claimed)


def alias_key(record):
    if not (record['platform_id'] or record['merchant_id']):
        return record['fingerprint']
    return json_text([record['fingerprint'], record['platform_id'], record['merchant_id']])


def candidates(db, record):
    if not has_order(record):
        return []
    return rows(db, f'''SELECT DISTINCT {','.join(f't.{field}' for field in CANDIDATE_FIELDS)}
                        FROM import_identities i JOIN transactions t ON t.id=i.transaction_id
                        WHERE (i.occurred_at,i.amount,i.direction)=(?,?,?) AND i.platform<>?
                        AND (i.platform_id<>'' OR i.merchant_id<>'')
                        AND t.status=? AND t.deleted=0 AND t.merged_into IS NULL
                        ORDER BY t.id LIMIT 8''', (*identity_tuple(record), record['platform'], record['status']))


def review_candidates(db, snapshot):
    for candidate in snapshot:
        current = get(db, 'transactions', candidate['id'])
        if current and not current['deleted'] and not current['merged_into']:
            yield {key: current[key] for key in CANDIDATE_FIELDS}


def in_batch_keys(record):
    platform, account_id = record['platform'], record['account_id']
    keys = [(platform, account_id, key, record[key]) for key in ('platform_id', 'merchant_id') if record[key]]
    if platform == 'jd':
        direction = record.get('identity_direction', record['direction'])
        keys = [(*key, direction, record['occurred_at'], record['amount']) for key in keys]
    return keys or [identity_tuple(record)]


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
    account_id = data.get('account_id') or BUILTIN_ACCOUNTS.get(platform) or 'account-0'
    need(db, 'accounts', account_id, '账户')
    account_rules = account_import_rules(db, account_id)
    if mapping.get('amount') is None or mapping.get('occurred_at') is None:
        raise Invalid('请映射时间和金额')
    if mapping.get('direction') is None and not fallback and platform != 'jd' and not any(item['import_direction'] for item in account_rules):
        raise Invalid('请选择方向列、默认方向或账户收支映射')
    start = parse_day(data['start']) if data.get('start') else None
    end = parse_day(data['end']) if data.get('end') else None
    if start and end and start > end:
        raise Invalid('导入日期范围无效')
    items = []
    seen = set(pending_records(db))
    seen_tuples = set()
    seen_unnumbered = set()
    claimed = set()
    errors = []
    outside = 0
    for row_line, values in data_rows:
        try:
            record = extract(values, columns, mapping, filename, row_line, platform, db, account_id, fallback, account_rules)
        except Invalid as exc:
            errors.append({'line': row_line, 'error': str(exc)})
            continue
        day = local_time(record['occurred_at']).date()
        if (start and day < start) or (end and day > end):
            outside += 1
            continue
        keys = in_batch_keys(record)
        numbers = has_order(record)
        signature = identity_tuple(record)
        existing = exact_match(db, record, claimed)
        duplicate = existing or any(key in seen for key in keys) or signature in (seen_unnumbered if numbers else seen_tuples)
        options = [] if duplicate else candidates(db, record)
        result = 'duplicate' if duplicate else 'pending' if options else 'new'
        items.append({'record': record, 'result': result, 'candidates': options})
        if numbers:
            seen_unnumbered.discard(signature)
            if existing:
                claimed.add(existing)
        elif not duplicate:
            seen_unnumbered.add(signature)
        seen_tuples.add(signature)
        seen.update(keys)
    counts = Counter(item['result'] for item in items)
    samples = [preview_row(item) for item in items[:12]]
    return {**meta, 'mapping': mapping, 'platform': platform, 'platform_label': PLATFORMS.get(platform, platform), 'account_id': account_id,
            'can_save_mapping': True, 'can_configure_preview_mapping': True,
            'counts': {key: counts[key] for key in ('new', 'duplicate', 'pending')}, 'error_count': len(errors),
            'errors': errors[:100], 'outside': outside, 'samples': samples,
            'template': {'name': platform, 'headers': header_signature, 'mapping': {**mapping, '_default_direction': fallback}}
            if data.get('save_template') and platform not in PLATFORMS else None}, items


def preview_row(item):
    return {**item, 'record': {key: value for key, value in item['record'].items() if key != 'source_rows'}}


def preview_page(items, page):
    pages = max(1, (len(items) + PREVIEW_PAGE_SIZE - 1) // PREVIEW_PAGE_SIZE)
    page = number(page, 1, pages)
    start = (page - 1) * PREVIEW_PAGE_SIZE
    return {'page': page, 'pages': pages, 'total': len(items),
            'items': [preview_row(item) for item in items[start:start + PREVIEW_PAGE_SIZE]]}


def edit_preview_classification(db, items, data):
    lines = data.get('lines')
    if not isinstance(lines, list) or not lines or any(type(line) is not int for line in lines):
        raise Invalid('请选择要修改的流水')
    selected = set(lines)
    records_to_edit = [item['record'] for item in items
                       if item['record']['source_line'] in selected and item['result'] != 'duplicate']
    if len(records_to_edit) != len(selected):
        raise Invalid('请选择本次预览中未跳过的流水')
    changes = {}
    if 'category_id' in data:
        category = need(db, 'categories', clean(data['category_id']), '匹配分类')
        if any(record['direction'] != category['direction'] for record in records_to_edit):
            raise Invalid('匹配分类与所选流水的收支方向不一致')
        changes['category_id'] = category['id']
    if 'division' in data:
        if any(record['direction'] != 'expense' for record in records_to_edit):
            raise Invalid('批量调整划分时请选择支出流水')
        changes['division'] = division_id(db, data['division']) if data['division'] is not None else None
    if not changes:
        raise Invalid('请选择要修改的分类或划分')
    for record in records_to_edit:
        record.update(changes)


def save_preview_mapping(db, account_id, items, data):
    line = data.get('line')
    if type(line) is not int:
        raise Invalid('请选择一条预览流水')
    records_to_edit = [item['record'] for item in items if item['result'] != 'duplicate']
    selected = next((record for record in records_to_edit if record['source_line'] == line), None)
    if selected is None or not selected['original_category']:
        raise Invalid('这条流水没有可用的原始分类')

    # Older forms only offered rules for the current account.
    legacy = not any(key in data for key in ('account_specific', 'pattern', 'mode'))
    account_specific = data.get('account_specific', legacy)
    if not isinstance(account_specific, bool):
        raise Invalid('适用账户无效')
    rule_account_id = account_id if account_specific else None
    fields = data.get('match_fields', [])
    allowed_fields = (*PREVIEW_MAPPING_FIELDS, 'original_merchant') if legacy else PREVIEW_MAPPING_FIELDS
    if not isinstance(fields, list) or any(key not in allowed_fields for key in fields):
        raise Invalid('匹配条件无效')
    if any(not selected.get(key) for key in fields):
        raise Invalid('所选匹配条件在原始流水中为空')
    apply_all = data.get('apply_all', False)
    if not isinstance(apply_all, bool):
        raise Invalid('适用范围无效')
    conditions = {'original_category': selected['original_category'], 'match_direction': selected['direction'],
                  **{key: selected[key] for key in fields if key in RULE_IMPORT_FIELDS}}
    if legacy:
        pattern = selected['original_merchant'] if 'original_merchant' in fields else ''
        mode = 'exact'
    else:
        pattern = data.get('pattern', '')
        if not isinstance(pattern, str):
            raise Invalid('商户匹配内容无效')
        pattern = clean(pattern)
        mode = choice(data.get('mode', 'contains'), ('contains', 'regex'), '商户匹配方式') if pattern else 'contains'
    targets = {key: data[key] for key in ('category_id', 'division') if key in data}
    if not targets:
        raise Invalid('请选择匹配分类或划分')
    if 'category_id' in targets:
        targets['category_id'] = need(db, 'categories', clean(targets['category_id']), '匹配分类')['id']
    if 'division' in targets:
        if selected['direction'] != 'expense':
            raise Invalid('只可调整支出流水的划分')
        if targets['division'] is not None:
            targets['division'] = division_id(db, targets['division'])

    scope = {'import_conditions': conditions, 'pattern': pattern, 'mode': mode}
    pattern_key = pattern if mode == 'regex' else pattern.casefold()
    existing = next((item for item in account_import_rules(db, account_id)
                     if item['account_id'] == rule_account_id and item['import_conditions'] == conditions
                     and (not pattern or item['mode'] == mode)
                     and (item['pattern'] if mode == 'regex' else item['pattern'].casefold()) == pattern_key), None)
    rule(db, {**(existing or {}), **scope, 'account_id': rule_account_id, **targets,
              **({'clear_division': targets['division'] is None} if 'division' in targets else {})},
         existing['id'] if existing else None)
    original = {**selected, 'match_direction': selected['direction']}
    if not matches_import_mapping(scope, original):
        raise Invalid('商户条件与当前流水不匹配，请调整关键词或正则')
    ordered = account_import_rules(db, account_id)

    def applies(record):
        original = {**record, 'match_direction': record['direction']}
        if not matches_import_mapping(scope, original):
            return False
        mapped = import_mapping(ordered, original)
        return all(mapped.get(key) == value for key, value in targets.items())

    if not applies(selected):
        raise Invalid('这笔流水已命中优先规则，请增加匹配条件或编辑该规则')
    matched = [record for record in records_to_edit if applies(record)] if apply_all else [selected]
    return targets, matched


def insert_record(db, batch_id, record, existing=None):
    source = {key: record[key] for key in ('platform','platform_id','merchant_id','source_file','source_line','raw_amount','original_category','fingerprint','timezone_offset')}
    occurred = datetime.fromtimestamp(record['occurred_at'], local_time(record['occurred_at']).tzinfo)
    values = {**record, 'amount': str(Decimal(record['amount']).scaleb(-2)), 'occurred_at': occurred}
    record_id = existing['id'] if existing else None
    if existing:
        if (existing['direction'], existing['status']) != (record['direction'], record['status']):
            raise Invalid('已有流水的收支类型或状态已变化，请重新检查两条流水')
        if one(db, 'SELECT 1 FROM refunds WHERE transaction_id=? AND deleted=0 AND occurred_at<?',
               (record_id, record['occurred_at'])):
            raise Invalid('导入记录的交易时间晚于已有退款，请保留账本记录并核对时间')
        values.update({key: existing[key] for key in ('reimbursement', 'budget_id', 'recurrence')})
        amortization = get(db, 'amortizations', record_id)
        if amortization and not amortization['deleted']:
            values['months'] = amortization['months']
            values['custom_amounts'] = [str(Decimal(value).scaleb(-2)) for value in json.loads(amortization['custom'])]
        if existing['fingerprint'] and not get(db, 'fingerprint_aliases', alias_key(existing)):
            save(db, 'fingerprint_aliases', alias_key(existing), {'transaction_id': record_id})
    record_id = transaction(db, values, record_id, provenance={**source, 'batch_id': batch_id})
    if existing:
        apply_platform_refund(db, record_id, record)
    elif record['returned']:
        refund(db, record_id, record['returned'], record['occurred_at'], '平台账单已退款')
    return record_id


def source_key(source):
    return json_text([source['platform'], source['mapped_fields'], source['unmatched_info']])


def save_source_rows(db, record_id, batch_id, record):
    added = 0
    identity = import_identity(record)
    save_import_identity(db, record_id, identity)
    for source in record.get('source_rows', []):
        if 'identity' in source and source['identity'] != identity:
            save_import_identity(db, record_id, source['identity'])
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
            record = {**record, 'review_basis': 'same_source_values', 'source_rows': list(record['source_rows'])}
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
        keep = choice(data.get('keep', 'ledger'), ('ledger', 'imported'), '保留记录')
        record_id = data.get('transaction_id')
        if record_id not in {candidate['id'] for candidate in json.loads(item['candidates'])}:
            raise Invalid('请从疑似匹配记录中选择')
        existing = get(db, 'transactions', record_id)
        while existing and existing['merged_into']:
            existing = get(db, 'transactions', existing['merged_into'])
        if not existing or existing['deleted']:
            raise Invalid('所选记录已删除，请重新检查流水')
        if 'candidate_revision' in data and (existing['id'] != record_id or existing['modified_seq'] != data['candidate_revision']):
            raise Invalid('账本记录已更新，请刷新页面后重新对比')
        record_id = existing['id']
        if keep == 'imported':
            matched = exact_match(db, record)
            if matched is not None and matched != record_id:
                raise Invalid('该账单流水已与另一条记录匹配，请重新检查流水')
            insert_record(db, item['batch_id'], record, existing)
        else:
            apply_platform_refund(db, record_id, record)
    else:
        record_id = exact_match(db, record) or insert_record(db, item['batch_id'], record)
    save_source_rows(db, record_id, item['batch_id'], record)
    save(db, 'fingerprint_aliases', alias_key(record), {'transaction_id': record_id})
    save(db, 'import_pending', pending_id, {'resolution': decision, 'transaction_id': record_id})
    return record_id
