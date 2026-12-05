import calendar
import json
import re
import sqlite3
import time
from pathlib import Path

from .domain import (ACCOUNT_TYPES, Invalid, SCHEMA_VERSION, TABLES, add_months, cents, choice, clean,
                     json_text, local_time, new_id, number, parse_day, parse_time, required, schedule, today)
from .icons import match_icon, validate_icon


def connect():
    db = sqlite3.connect(':memory:', isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA temp_store=MEMORY')
    return db


def rows(db, query, args=()):
    return [dict(row) for row in db.execute(query, args)]


def one(db, query, args=()):
    row = db.execute(query, args).fetchone()
    return dict(row) if row is not None else None


def get(db, table, record_id):
    assert table in TABLES
    return one(db, f'SELECT * FROM {table} WHERE id=?', (record_id,))


def need(db, table, record_id, label):
    record = get(db, table, record_id)
    if not record or record.get('deleted') or record.get('merged_into'):
        raise Invalid(f'{label}不存在')
    return record


def save(db, table, record_id, values):
    assert table in TABLES
    previous = get(db, table, record_id)
    if previous and all(previous.get(field) == value for field, value in values.items()):
        return record_id
    action = 'delete' if values.get('deleted') else 'update' if previous else 'insert'
    device_id = db.execute('SELECT device_id FROM ledger WHERE id=1').fetchone()[0]
    sequence = db.execute(
        'INSERT INTO operations(id,device_id,entity,target_id,action,changes,created_at) VALUES(?,?,?,?,?,?,?)',
        (new_id(), device_id, table, record_id, action,
         json_text({'before': previous, 'after': {**(previous or {}), 'id': record_id, **values}}),
         int(time.time())),
    ).lastrowid
    fields = {**values, 'modified_seq': sequence}
    if previous:
        setters = ','.join(f'{field}=?' for field in fields)
        db.execute(f'UPDATE {table} SET {setters} WHERE id=?', (*fields.values(), record_id))
    else:
        fields.update(id=record_id, created_seq=sequence)
        placeholders = ','.join('?' for _ in fields)
        db.execute(f'INSERT INTO {table}({",".join(fields)}) VALUES({placeholders})', tuple(fields.values()))
    return record_id


SEEDS = (
    ('餐饮', '基本', '外卖 买菜 餐厅'), ('交通', '基本', '公共交通 打车 加油'),
    ('日用', '基本', '生活用品 家居'), ('住房', '基本', '房租 水电物业'),
    ('医疗', '基本', '看诊 药品'), ('通讯', '基本', '话费 宽带'),
    ('文教', '提升', '图书 课程'), ('娱乐', '提升', '游戏 影音'),
    ('服饰', '提升', '衣物 鞋包'), ('社交', '提升', '礼物 聚会'), ('订阅', '提升', '会员 软件'),
    ('数码', '溢价', '手机 电脑 配件'), ('旅行', '溢价', '住宿 景点'),
    ('服务', '溢价', '大额服务'), ('烟酒', '溢价', '烟酒茶'), ('其他支出', '基本', '未分类'),
)
RULE_IMPORT_FIELDS = ('original_category', 'original_direction', 'original_division', 'match_direction')


def migrate(db):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version == SCHEMA_VERSION:
        return False
    if version not in (1, 2, 3, 4, 5, 6):
        raise Invalid('数据库版本不受此版本支持')
    if version == 1:
        migrate_catalog_icons(db)
    for target_version, name in ((3, '003_independent_divisions.sql'), (4, '004_import_sources.sql'),
                                 (5, '005_account_import_mappings.sql')):
        if version >= target_version:
            continue
        script = Path(__file__).with_name('migrations').joinpath(name).read_text(encoding='utf-8')
        try:
            db.executescript(f'BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version = {target_version};\nCOMMIT;')
        except BaseException:
            db.rollback()
            raise
    if version < 6:
        migrate_unified_rules(db)
    migrate_import_identities(db)
    return True


def migrate_import_identities(db):
    from .importing import backfill_import_identities

    script = Path(__file__).with_name('migrations').joinpath('007_import_identities.sql').read_text(encoding='utf-8')
    try:
        db.executescript('BEGIN IMMEDIATE;\n' + script)
        backfill_import_identities(db)
        db.execute('PRAGMA user_version = 7')
        db.commit()
    except BaseException:
        db.rollback()
        raise


def migrate_unified_rules(db):
    script = Path(__file__).with_name('migrations').joinpath('006_unified_rules.sql').read_text(encoding='utf-8')
    try:
        db.executescript('BEGIN IMMEDIATE;\n' + script)
        for account in rows(db, "SELECT id,import_mappings FROM accounts WHERE import_mappings<>'[]'"):
            for data in json.loads(account['import_mappings']):
                rule(db, legacy_import_rule(account['id'], data))
        db.execute('ALTER TABLE accounts DROP COLUMN import_mappings')
        db.execute('PRAGMA user_version = 6')
        db.commit()
    except BaseException:
        db.rollback()
        raise


def migrate_catalog_icons(db):
    script = Path(__file__).with_name('migrations').joinpath('002_catalog.sql').read_text(encoding='utf-8')
    try:
        db.executescript('BEGIN IMMEDIATE;\n' + script)
        for rank, (name, icon, color) in enumerate((('基本', 'heart', '#2e7655'), ('提升', 'sparkles', '#78a875'),
                                                      ('溢价', 'diamond', '#bc8e51')), start=1):
            # Retain the legacy value as the ID so transactions, rules and budget scopes still resolve.
            save(db, 'divisions', name, dict(name=name, icon=icon, color=color, sort_order=rank * 10))
        matched = {}
        for row in rows(db, 'SELECT id, name, parent_id, direction FROM categories ORDER BY parent_id IS NOT NULL'):
            fallback = matched.get(row['parent_id'], 'wallet' if row['direction'] == 'income' else 'tag')
            icon = match_icon(row['name'], fallback)
            matched[row['id']] = icon
            db.execute('UPDATE categories SET icon=? WHERE id=?', (icon, row['id']))
        db.execute('PRAGMA user_version = 2')
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize(db, username):
    db.executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
    db.execute('INSERT INTO owner VALUES(1,?)', (username,))
    db.execute('INSERT INTO ledger VALUES(1,1,?)', (new_id(),))
    migrate(db)
    db.execute('BEGIN')
    for index, (name, division, children) in enumerate(SEEDS):
        root = f'category-expense-{index}'
        icon = match_icon(name)
        save(db, 'categories', root, dict(name=name, parent_id=None, direction='expense', default_division=division, months=0, icon=icon))
        for child_index, child in enumerate(children.split()):
            save(db, 'categories', f'{root}-{child_index}',
                 dict(name=child, parent_id=root, direction='expense', default_division=division, months=0, icon=match_icon(child, icon)))
    for index, name in enumerate(('工资', '奖金', '报销回款', '投资收益', '其他收入')):
        save(db, 'categories', f'category-income-{index}',
             dict(name=name, parent_id=None, direction='income', default_division='基本', months=0, icon=match_icon(name, 'wallet')))
    account_names = ('现金', '微信支付', '支付宝', '京东白条')
    for index, (name, kind) in enumerate(zip(account_names, ('现金', '第三方支付', '第三方支付', '信用支付'))):
        save(db, 'accounts', f'account-{index}', dict(name=name, type=kind, opening=0))
    save(db, 'settings', 'local', {'amortization_hint': 100000})
    db.commit()


def account(db, data, record_id=None):
    if record_id:
        need(db, 'accounts', record_id, '账户')
    return save(db, 'accounts', record_id or new_id(), {
        'name': required(data.get('name'), '账户名称', 40),
        'type': choice(data.get('type'), ACCOUNT_TYPES, '账户类型'),
        'opening': cents(data.get('opening', '0'), signed=True, zero=True),
    })


def category(db, data, record_id=None):
    previous = need(db, 'categories', record_id, '分类') if record_id else None
    direction = choice(data.get('direction'), ('expense', 'income'), '分类方向')
    name = required(data.get('name'), '分类名称', 40)
    parent = data.get('parent_id') or None
    fallback = 'wallet' if direction == 'income' else 'tag'
    if parent:
        parent_row = need(db, 'categories', parent, '大类')
        if parent_row['parent_id'] or parent_row['direction'] != direction or parent == record_id:
            raise Invalid('子类必须挂在同方向的大类下')
        fallback = parent_row['icon']
    if previous and previous['direction'] != direction:
        raise Invalid('已有分类的方向不可更改')
    if parent and db.execute('SELECT 1 FROM categories WHERE parent_id=?', (record_id,)).fetchone():
        raise Invalid('请先移走已有子类')
    icon = data.get('icon', previous['icon'] if previous else '')
    default_division = data.get('default_division', data.get('division', previous['default_division'] if previous else None))
    return save(db, 'categories', record_id or new_id(), {
        'name': name, 'direction': direction, 'icon': validate_icon(icon) if icon else match_icon(name, fallback),
        'default_division': division_id(db, default_division) if default_division else None, 'parent_id': parent,
        'months': number(data.get('months') or 0) if direction == 'expense' else 0,
    })


def division_id(db, value):
    if not isinstance(value, str):
        raise Invalid('请选择划分')
    return need(db, 'divisions', value, '划分')['id']


def division(db, data, record_id=None):
    previous = need(db, 'divisions', record_id, '划分') if record_id else None
    color = data.get('color', previous['color'] if previous else '#2e7655')
    if not isinstance(color, str) or not re.fullmatch(r'#[a-fA-F0-9]{6}', color):
        raise Invalid('请选择有效的颜色')
    name = required(data.get('name'), '划分名称', 40)
    order = data.get('sort_order', previous['sort_order'] if previous else None)
    if order is None:
        order = min(9999, db.execute('SELECT coalesce(max(sort_order), 0) FROM divisions').fetchone()[0] + 10)
    return save(db, 'divisions', record_id or new_id(), {
        'name': name, 'color': color.lower(), 'sort_order': number(order, 0, 9999),
    })


def rule(db, data, record_id=None):
    if record_id:
        need(db, 'rules', record_id, '商户规则')
    pattern = clean(data.get('pattern'), 250)
    mode = choice(data.get('mode', 'contains'), ('contains', 'regex', 'exact'), '匹配方式')
    if mode == 'regex':
        try:
            re.compile(pattern)
        except re.error:
            raise Invalid('正则表达式格式无效') from None
    target = data.get('category_id') or None
    division = data.get('division') or None
    clear_division = bool(data.get('clear_division'))
    account_id = data.get('account_id') or None
    if account_id:
        account_id = need(db, 'accounts', clean(account_id), '账户')['id']
    conditions = data.get('import_conditions', {})
    if not isinstance(conditions, dict) or any(key not in RULE_IMPORT_FIELDS or not isinstance(value, str)
                                               for key, value in conditions.items()):
        raise Invalid('账单匹配条件无效')
    conditions = {key: required(value, '原始字段') for key, value in conditions.items()}
    if not pattern and not any(key != 'match_direction' for key in conditions):
        raise Invalid('请输入商户条件或至少一个账单原始字段')
    scoped_direction = conditions.get('match_direction')
    if scoped_direction is not None:
        choice(scoped_direction, ('expense', 'income'), '匹配方向')
    import_direction = data.get('import_direction') or None
    if import_direction is not None:
        choice(import_direction, ('expense', 'income', 'excluded'), '导入收支类型')
    if scoped_direction and import_direction:
        raise Invalid('按当前收支方向匹配的规则只可设置分类或划分')
    import_only = bool(conditions or import_direction or data.get('import_only'))
    months = data.get('months')
    months = number(months) if months not in ('', None) else None
    if target:
        category = need(db, 'categories', clean(target), '分类')
        expected = scoped_direction or import_direction
        if expected in ('expense', 'income') and category['direction'] != expected:
            raise Invalid('匹配分类与收支类型不一致')
        target = category['id']
    if division:
        division_id(db, division)
    if clear_division and division:
        raise Invalid('请选择设置或清空划分')
    if not target and not division and not clear_division and months is None and not import_direction:
        raise Invalid('规则至少需要一个修改项')
    return save(db, 'rules', record_id or new_id(), {
        'pattern': pattern, 'mode': mode, 'priority': number(data.get('priority', 0), 0, 9999),
        'category_id': target, 'division': division, 'months': months,
        'account_id': account_id, 'import_conditions': json_text(conditions), 'import_direction': import_direction,
        'clear_division': int(clear_division), 'import_only': int(import_only),
    })


def legacy_import_rule(account_id, data):
    fields = (*RULE_IMPORT_FIELDS, 'original_merchant')
    if any(key in data and not isinstance(data[key], str) for key in fields):
        raise Invalid('账单匹配条件无效')
    conditions = {key: clean(data[key]) for key in RULE_IMPORT_FIELDS if clean(data.get(key))}
    return {
        'account_id': account_id, 'pattern': clean(data.get('original_merchant')), 'mode': 'exact',
        'import_conditions': conditions,
        'import_direction': data.get('direction'), 'category_id': data.get('category_id'),
        'division': data.get('division'), 'clear_division': 'division' in data and data['division'] is None,
        'import_only': True,
    }


def rule_catalog(db):
    return [{**item, 'import_conditions': json.loads(item['import_conditions'])}
            for item in rows(db, 'SELECT * FROM rules WHERE deleted=0 ORDER BY priority DESC, id')]


def merchant_matches(item, merchant):
    if not item['pattern']:
        return True
    if item['mode'] == 'contains':
        return item['pattern'].casefold() in merchant.casefold()
    if item['mode'] == 'exact':
        return item['pattern'].casefold() == merchant.casefold()
    return re.search(item['pattern'], merchant, re.IGNORECASE) is not None


def match_rule(db, merchant, direction, account_id):
    if not merchant or direction == 'transfer':
        return None
    for item in rows(db, '''SELECT r.* FROM rules r LEFT JOIN categories c ON c.id=r.category_id
                            WHERE r.deleted=0 AND r.pattern<>'' AND r.import_only=0 AND (c.id IS NULL OR c.direction=?)
                              AND (r.account_id IS NULL OR r.account_id=?)
                            ORDER BY r.account_id IS NULL,r.priority DESC,r.id''', (direction, account_id)):
        if merchant_matches(item, merchant):
            return item
    return None


def defaults(db, direction, merchant='', category_id=None, fallback_category=None, account_id=None):
    choice(direction, ('expense', 'income', 'transfer'), '方向')
    merchant = clean(merchant)
    if not account_id:
        account_row = one(db, '''SELECT account_id FROM transactions WHERE platform='manual' AND deleted=0
                                  AND merged_into IS NULL AND adjustment=0 AND coalesce(transfer_side,-1)=-1
                                  ORDER BY created_seq DESC LIMIT 1''')
        account_id = account_row['account_id'] if account_row else 'account-0'
    matched = match_rule(db, merchant, direction, account_id)
    target = category_id or (matched and matched['category_id']) or fallback_category
    if not target and direction != 'transfer':
        target = 'category-income-4' if direction == 'income' else 'category-expense-15-0'
    selected = get(db, 'categories', target) if target else None
    return {
        'account_id': account_id, 'category_id': target,
        'division': None if matched and matched['clear_division']
        else (matched and matched['division']) or (selected and selected['default_division']),
        'months': (matched['months'] if matched and matched['months'] is not None else (selected and selected['months'])) or 0,
    }


def transaction(db, data, record_id=None, provenance=None):
    previous = need(db, 'transactions', record_id, '交易') if record_id else None
    if previous and (previous['transfer_side'] == 1 or previous['adjustment'] or previous['disposal_for']):
        raise Invalid('此系统流水不能直接编辑')
    direction = choice(data.get('direction'), ('expense', 'income', 'transfer'), '方向')
    status = choice(data.get('status', previous['status'] if previous else 'actual'),
                    ('actual', 'virtual', 'excluded'), '状态')
    if previous and previous['status'] == 'virtual' and status != 'virtual':
        raise Invalid('请使用确认入账操作')
    if status == 'virtual' and direction != 'expense':
        raise Invalid('虚拟账单仅支持支出')
    if direction == 'transfer' and status != 'actual':
        raise Invalid('转账须为真实交易')
    merchant = clean(data.get('merchant'))
    preset = defaults(db, direction, merchant, data.get('category_id'), account_id=data.get('account_id'))
    target = preset['category_id'] if direction != 'transfer' else None
    if target and need(db, 'categories', target, '分类')['direction'] != direction:
        raise Invalid('分类方向与交易不一致')
    stored_division = previous['division'] if previous else preset['division']
    division = (data.get('division', stored_division) or None) if target else None
    if division:
        division_id(db, division)
    account_id = data.get('account_id') or preset['account_id']
    need(db, 'accounts', account_id, '账户')
    amount = cents(data.get('amount'))
    timestamp, offset = parse_time(data.get('occurred_at'))
    record_id = record_id or new_id()
    refunds = db.execute('SELECT coalesce(sum(amount),0) FROM refunds WHERE transaction_id=? AND deleted=0', (record_id,)).fetchone()[0]
    linked = rows(db, '''SELECT amount FROM transactions WHERE reimbursement_for=? AND deleted=0
                         AND merged_into IS NULL AND status='actual' ''', (record_id,))
    if (refunds or linked) and (direction != 'expense' or status != 'actual'):
        raise Invalid('已有退款或报销回款的支出必须保留为真实支出')
    if amount < refunds + sum(row['amount'] for row in linked):
        raise Invalid('支出金额不能低于退款与报销回款合计')
    amort = get(db, 'amortizations', record_id)
    if amort and amort['ended_month'] and (not previous or any((previous['direction'] != direction,
            previous['status'] != status, previous['amount'] != amount, previous['occurred_at'] != timestamp,
            previous['account_id'] != account_id, previous['category_id'] != target,
            previous['division'] != division,
            number(data.get('months') or 0) != amort['months']))):
        raise Invalid('已结束分摊的交易只可修改商户与备注')
    group = previous['transfer_group'] if previous else None
    if previous and previous['direction'] == 'transfer' and direction != 'transfer':
        raise Invalid('已有转账不能改变方向')
    if direction == 'transfer':
        destination = need(db, 'accounts', data.get('destination_id'), '转入账户')['id']
        if destination == account_id:
            raise Invalid('转出和转入账户必须不同')
        group = group or new_id()
    reimbursement = choice(data.get('reimbursement', 'none'), ('none', 'eligible', 'pending', 'reimbursed'), '报销状态')
    if linked:
        reimbursement = 'reimbursed'
    elif reimbursement == 'reimbursed':
        reimbursement = 'pending'
    reimbursement_for = previous['reimbursement_for'] if previous else None
    if reimbursement_for:
        if direction != 'income' or status != 'actual':
            raise Invalid('已关联报销的流水必须保留为真实收入')
        validate_reimbursement(db, reimbursement_for, record_id, amount)
    budget_id = data.get('budget_id') or None
    if budget_id:
        need(db, 'budgets', budget_id, '预算包')
    recurrence = (data.get('recurrence') or None) if direction == 'expense' else None
    if recurrence:
        choice(recurrence, ('month', 'year'), '周期')
    values = dict(direction=direction, status=status, amount=amount, occurred_at=timestamp,
                  timezone_offset=offset, account_id=account_id, category_id=target, division=division,
                  merchant=merchant, note=clean(data.get('note'), 1500), transfer_group=group,
                  transfer_side=-1 if group else None, reimbursement=reimbursement if direction == 'expense' else 'none',
                  budget_id=budget_id, recurrence=recurrence if status == 'virtual' or previous else None,
                  recurrence_day=(previous['recurrence_day'] if previous and previous['occurred_at'] == timestamp
                                  and previous['recurrence_day'] else local_time(timestamp).day) if recurrence else None,
                  recurrence_paused=int(bool(data.get('recurrence_paused', previous and previous['recurrence_paused']))))
    save(db, 'transactions', record_id, {**values, **(provenance or {})})
    if group:
        pair = one(db, 'SELECT id FROM transactions WHERE transfer_group=? AND transfer_side=1', (group,))
        save(db, 'transactions', pair['id'] if pair else new_id(),
             {**values, 'account_id': destination, 'transfer_side': 1})
    months = number(data['months'] or 0) if 'months' in data else preset['months']
    if direction == 'expense' and status != 'excluded' and months and not (amort and amort['ended_month']):
        purchase = local_time(timestamp).date().replace(day=1)
        if (purchase.year * 12 + purchase.month - 1 + months) // 12 > 9998:
            raise Invalid('分摊结束月份超出范围')
        custom = [cents(value, zero=True) for value in data.get('custom_amounts', [])]
        schedule(amount, months, custom)
        save(db, 'amortizations', record_id, dict(months=months, custom=json_text(custom), ended_month=None, deleted=0))
    elif amort and not amort['ended_month']:
        save(db, 'amortizations', record_id, {'deleted': 1})
    return record_id


def delete_transaction(db, record_id):
    record = need(db, 'transactions', record_id, '交易')
    if record['disposal_for']:
        raise Invalid('处置记录随原交易管理')
    ids = [record_id]
    if record['transfer_group']:
        ids = [row['id'] for row in rows(db, 'SELECT id FROM transactions WHERE transfer_group=?', (record['transfer_group'],))]
    for item in ids:
        save(db, 'transactions', item, {'deleted': 1})
    for row in rows(db, 'SELECT id FROM transactions WHERE disposal_for=? AND deleted=0', (record_id,)):
        save(db, 'transactions', row['id'], {'deleted': 1})
    if record['reimbursement_for']:
        refresh_reimbursement(db, record['reimbursement_for'])
    for row in rows(db, 'SELECT id FROM transactions WHERE reimbursement_for=? AND deleted=0', (record_id,)):
        save(db, 'transactions', row['id'], {'reimbursement_for': None})


def batch_edit(db, data):
    ids = data.get('ids', [])
    if not isinstance(ids, list) or not ids or len(ids) > 500:
        raise Invalid('请选择 1 至 500 笔交易')
    changes = {key: data[key] for key in ('category_id', 'account_id') if data.get(key)}
    if 'division' in data and data['division'] != '':
        changes['division'] = division_id(db, data['division']) if data['division'] is not None else None
    if not changes:
        raise Invalid('请选择修改项')
    for item in dict.fromkeys(ids):
        row = need(db, 'transactions', item, '交易')
        if row['adjustment'] or row['disposal_for'] or row['direction'] == 'transfer':
            raise Invalid('转账、处置与校准请单独管理')
        if 'account_id' in changes:
            need(db, 'accounts', changes['account_id'], '账户')
        if 'category_id' in changes and need(db, 'categories', changes['category_id'], '分类')['direction'] != row['direction']:
            raise Invalid('目标分类方向与所选交易不一致')
        if 'division' in changes and row['direction'] != 'expense':
            raise Invalid('批量调整划分时请选择支出交易')
        save(db, 'transactions', item, changes)
        if 'division' in changes:
            for disposal in rows(db, 'SELECT id FROM transactions WHERE disposal_for=? AND deleted=0', (item,)):
                save(db, 'transactions', disposal['id'], {'division': changes['division']})
    return len(set(ids))


def replay_rules(db):
    changes = []
    for record in rows(db, '''SELECT * FROM transactions WHERE deleted=0 AND merged_into IS NULL
                             AND adjustment=0 AND disposal_for IS NULL AND direction<>'transfer' '''):
        matched = match_rule(db, record['merchant'], record['direction'], record['account_id'])
        if not matched:
            continue
        fields = {key: matched[key] for key in ('category_id', 'division') if matched[key] and matched[key] != record[key]}
        if matched['clear_division'] and record['division'] is not None:
            fields['division'] = None
        amort = get(db, 'amortizations', record['id'])
        months = matched['months']
        if months is not None and record['direction'] == 'expense' and record['status'] != 'excluded' and not (amort and amort['ended_month']):
            new_amort = dict(months=months, custom='[]', ended_month=None, deleted=0) if months else {'deleted': 1}
            if (months and (not amort or amort['deleted'] or amort['months'] != months)) or (not months and amort and not amort['deleted']):
                save(db, 'amortizations', record['id'], new_amort)
                changes.append(('amortizations', record['id'], amort, get(db, 'amortizations', record['id'])['modified_seq']))
        if fields:
            save(db, 'transactions', record['id'], fields)
            changes.append(('transactions', record['id'], {key: record[key] for key in fields}, get(db, 'transactions', record['id'])['modified_seq']))
    return changes


def undo_rules(db, changes):
    for table, record_id, previous, sequence in changes:
        current = get(db, table, record_id)
        if current['modified_seq'] != sequence:
            raise Invalid('回放后交易已有后续修改，无法整体撤销')
        fields = previous if previous is not None else {'deleted': 1}
        save(db, table, record_id, {key: value for key, value in fields.items()
                                    if key not in ('id', 'created_seq', 'modified_seq')})


def refund_total(db, transaction_id):
    return db.execute('SELECT coalesce(sum(amount),0) FROM refunds WHERE transaction_id=? AND deleted=0', (transaction_id,)).fetchone()[0]


def validate_reimbursement(db, expense_id, income_id, amount):
    expense = need(db, 'transactions', expense_id, '原支出')
    if expense['direction'] != 'expense' or expense['status'] != 'actual' or expense['adjustment'] or expense['reimbursement'] == 'none':
        raise Invalid('请选择已标为可报销的真实支出')
    already = db.execute('''SELECT coalesce(sum(amount),0) FROM transactions WHERE reimbursement_for=?
                            AND id<>? AND deleted=0 AND merged_into IS NULL''', (expense_id, income_id)).fetchone()[0]
    if already + amount + refund_total(db, expense_id) > expense['amount']:
        raise Invalid('报销与退款合计不能超过原金额')


def refresh_reimbursement(db, expense_id):
    linked = db.execute('SELECT 1 FROM transactions WHERE reimbursement_for=? AND deleted=0 AND merged_into IS NULL', (expense_id,)).fetchone()
    save(db, 'transactions', expense_id, {'reimbursement': 'reimbursed' if linked else 'pending'})


def link_reimbursement(db, expense_id, income_id):
    income = need(db, 'transactions', income_id, '报销回款')
    if income['direction'] != 'income' or income['status'] != 'actual' or income['adjustment']:
        raise Invalid('请选择真实收入作为报销回款')
    validate_reimbursement(db, expense_id, income_id, income['amount'])
    save(db, 'transactions', income_id, {'reimbursement_for': expense_id})
    refresh_reimbursement(db, expense_id)
    if income['reimbursement_for'] and income['reimbursement_for'] != expense_id:
        refresh_reimbursement(db, income['reimbursement_for'])


def refund(db, record_id, amount, timestamp, note=''):
    record = need(db, 'transactions', record_id, '原支出')
    if record['direction'] != 'expense' or record['status'] != 'actual' or record['adjustment'] or record['disposal_for']:
        raise Invalid('退款只能关联真实支出')
    if timestamp < record['occurred_at']:
        raise Invalid('退款日期不能早于原支出')
    linked = db.execute('''SELECT coalesce(sum(amount),0) FROM transactions WHERE reimbursement_for=?
                           AND deleted=0 AND merged_into IS NULL''', (record_id,)).fetchone()[0]
    if amount <= 0 or amount + refund_total(db, record_id) + linked > record['amount']:
        raise Invalid('退款与报销合计不能超过原金额')
    return save(db, 'refunds', new_id(), dict(transaction_id=record_id, amount=amount, occurred_at=timestamp, note=note))


def finish_amortization(db, record_id, date_text):
    record = need(db, 'transactions', record_id, '原支出')
    amort = need(db, 'amortizations', record_id, '分摊')
    if record['status'] != 'actual' or amort['ended_month']:
        raise Invalid('只有进行中的真实支出可终止分摊')
    stop = parse_day(date_text)
    first = local_time(record['occurred_at']).date().replace(day=1)
    count = (stop.year - first.year) * 12 + stop.month - first.month
    if stop < local_time(record['occurred_at']).date() or count >= amort['months']:
        raise Invalid('处置日期须在分摊期间内')
    remainder = sum(schedule(record['amount'], amort['months'], json.loads(amort['custom']))[count:])
    if remainder:
        timestamp, offset = parse_time(date_text)
        save(db, 'transactions', new_id(), dict(direction='expense', amount=remainder, occurred_at=timestamp,
             timezone_offset=offset, account_id=record['account_id'], category_id=record['category_id'],
             division=record['division'], merchant=record['merchant'], note='长期采购处置', status='actual',
             disposal_for=record_id, platform='system'))
    save(db, 'amortizations', record_id, {'ended_month': stop.replace(day=1).isoformat()})


def roll_recurrences(db):
    today_text = today().isoformat()
    while True:
        pending = rows(db, '''SELECT t.* FROM transactions t WHERE t.deleted=0 AND t.recurrence IS NOT NULL
                         AND t.recurrence_paused=0 AND t.merged_into IS NULL
                         AND (t.status='actual' OR date(t.occurred_at,'unixepoch','+8 hours')<=?)
                         AND NOT EXISTS (SELECT 1 FROM transactions child WHERE child.recurrence_parent=t.id)''', (today_text,))
        if not pending:
            break
        for record in pending:
            previous = local_time(record['occurred_at'])
            next_day = add_months(previous.date().replace(day=1), 12 if record['recurrence'] == 'year' else 1)
            next_day = next_day.replace(day=min(record['recurrence_day'] or previous.day, calendar.monthrange(next_day.year, next_day.month)[1]))
            fields = {key: record[key] for key in ('direction', 'amount', 'timezone_offset', 'account_id', 'category_id',
                      'division', 'merchant', 'note', 'budget_id', 'recurrence', 'recurrence_day')}
            new_record = save(db, 'transactions', new_id(), {**fields, 'status': 'virtual', 'recurrence_parent': record['id'],
                              'occurred_at': int(previous.replace(year=next_day.year, month=next_day.month, day=next_day.day).timestamp())})
            amort = get(db, 'amortizations', record['id'])
            if amort and not amort['deleted'] and not amort['ended_month']:
                save(db, 'amortizations', new_record, {'months': amort['months'], 'custom': amort['custom']})


def confirm_virtual(db, record_id):
    record = need(db, 'transactions', record_id, '虚拟账单')
    if record['status'] != 'virtual':
        raise Invalid('这笔账单已处理')
    save(db, 'transactions', record_id, {'status': 'actual'})
    roll_recurrences(db)


def pause_recurrence(db, record_id, paused):
    current = need(db, 'transactions', record_id, '周期账单')
    if not current['recurrence']:
        raise Invalid('该账单没有周期')
    chain = rows(db, '''WITH RECURSIVE up(id,parent) AS (
                        SELECT id,recurrence_parent FROM transactions WHERE id=? UNION ALL
                        SELECT t.id,t.recurrence_parent FROM transactions t JOIN up ON up.parent=t.id), down(id) AS (
                        SELECT id FROM up WHERE parent IS NULL UNION ALL
                        SELECT t.id FROM transactions t JOIN down ON t.recurrence_parent=down.id)
                        SELECT id FROM down''', (record_id,))
    for item in chain:
        save(db, 'transactions', item['id'], {'recurrence_paused': int(paused)})
    if not paused:
        roll_recurrences(db)


def merge(db, main_id, other_id):
    main = need(db, 'transactions', main_id, '主记录')
    other = need(db, 'transactions', other_id, '待合并记录')
    if main_id == other_id or main['direction'] != other['direction'] or main['amount'] != other['amount']:
        raise Invalid('合并需要方向和金额相同的两条不同记录')
    if any(item['direction'] == 'transfer' or item['adjustment'] or item['disposal_for'] or item['status'] == 'virtual'
           or item['reimbursement_for'] or item['recurrence'] for item in (main, other)):
        raise Invalid('请选择普通的真实或排除流水')
    if one(db, '''SELECT 1 FROM transactions WHERE deleted=0 AND (disposal_for IN (?,?) OR reimbursement_for IN (?,?))''',
           (main_id, other_id, main_id, other_id)):
        raise Invalid('请保留已关联处置或报销的流水')
    if refund_total(db, main_id) + refund_total(db, other_id) > main['amount']:
        raise Invalid('合并后的退款合计超过原金额')
    for item in rows(db, 'SELECT * FROM refunds WHERE transaction_id=? AND deleted=0', (other_id,)):
        save(db, 'refunds', item['id'], {'transaction_id': main_id})
    amort = get(db, 'amortizations', other_id)
    if amort and not amort['deleted']:
        main_amort = get(db, 'amortizations', main_id)
        if not main_amort or main_amort['deleted']:
            save(db, 'amortizations', main_id, {'months': amort['months'], 'custom': amort['custom'], 'deleted': 0})
    save(db, 'transactions', other_id, {'merged_into': main_id})
