from collections import defaultdict
from datetime import timedelta
from statistics import median
import json

from .domain import (Invalid, UNASSIGNED_DIVISION, add_months, allocated, cents, choice, clean, json_text,
                     local_time, midnight, new_id, number, parse_day, parse_time, period, required, schedule, today)
from .ledger import division_id, need, rows, save


def categories(db):
    return rows(db, '''SELECT c.*, coalesce(p.name || ' / ', '') || c.name AS label
                       FROM categories c LEFT JOIN categories p ON p.id=c.parent_id
                       ORDER BY c.direction DESC, coalesce(c.parent_id,c.id), c.parent_id IS NOT NULL, c.id''')


def dataset(db):
    records = rows(db, '''WITH reimburse AS (
                          SELECT reimbursement_for AS id,sum(amount) AS amount FROM transactions
                          WHERE reimbursement_for IS NOT NULL AND deleted=0 AND merged_into IS NULL GROUP BY reimbursement_for
                         ) SELECT t.*, a.months, a.custom, a.ended_month, p.account_id AS destination_id,
                           coalesce(r.amount,0) AS reimbursement_total
                           FROM transactions t LEFT JOIN amortizations a ON t.id=a.id AND a.deleted=0
                           LEFT JOIN transactions p ON t.transfer_group=p.transfer_group AND p.transfer_side=1
                           LEFT JOIN reimburse r ON t.id=r.id
                           WHERE t.deleted=0 AND t.merged_into IS NULL ORDER BY t.occurred_at DESC,t.id DESC''')
    refunds = defaultdict(list)
    for item in rows(db, 'SELECT * FROM refunds WHERE deleted=0 ORDER BY occurred_at,id'):
        refunds[item['transaction_id']].append(item)
    lookup = {row['id']: row for row in records}
    for record in records:
        record['day'] = local_time(record['occurred_at']).date()
        record['refunds'] = refunds[record['id']]
        record['refund_total'] = sum(item['amount'] for item in record['refunds'])
        if record['months']:
            record['custom_amounts'] = json.loads(record['custom'])
            amounts = schedule(record['amount'], record['months'], record['custom_amounts'])
            purchase = record['day'].replace(day=1)
            record['schedule'] = []
            for index, amount in enumerate(amounts):
                first = add_months(purchase, index)
                if record['ended_month'] and first.isoformat() >= record['ended_month']:
                    break
                record['schedule'].append((first, add_months(first, 1), amount))
        if record['disposal_for']:
            record['source'] = lookup[record['disposal_for']]
    return records


def filtered(records, catalog, query):
    low = cents(query['min_amount'], zero=True) if query.get('min_amount') else 0
    high = cents(query['max_amount'], zero=True) if query.get('max_amount') else None
    if high is not None and low > high:
        raise Invalid('最低金额不能高于最高金额')
    keyword = clean(query.get('keyword')).casefold()
    merchant = clean(query.get('merchant')).casefold()
    return [row for row in records if low <= row['amount'] and (high is None or row['amount'] <= high)
            and (not query.get('account_id') or query['account_id'] in (row['account_id'], row['destination_id']))
            and (not query.get('category_id') or query['category_id'] in (row['category_id'], catalog.get(row['category_id'], {}).get('parent_id')))
            and (not query.get('division') or query['division'] == (row['division'] or UNASSIGNED_DIVISION))
            and (not query.get('status') or query['status'] == row['status'])
            and (not query.get('direction') or query['direction'] == row['direction'])
            and merchant in row['merchant'].casefold()
            and keyword in ' '.join((row['merchant'], row['note'], row['platform_id'], row['merchant_id'], row['original_category'])).casefold()]


def scope_value(row, start, stop, mode, self_paid=False):
    if row['status'] != 'actual' or row['adjustment'] or row['direction'] != 'expense':
        return 0
    if mode == 'cash':
        if row['disposal_for']:
            return 0
        return ((row['amount'] if start <= row['day'] < stop else 0)
                - sum(item['amount'] for item in row['refunds'] if start <= local_time(item['occurred_at']).date() < stop)
                - (row['reimbursement_total'] if self_paid and start <= row['day'] < stop else 0))
    origin = row.get('source', row)
    net = origin['amount'] - origin['refund_total'] - (origin['reimbursement_total'] if self_paid else 0)
    if row['disposal_for']:
        used = origin['amount'] - row['amount']
        return net - used * net // origin['amount'] if start <= row['day'] < stop else 0
    if not row['months']:
        return net if start <= row['day'] < stop else 0
    total = 0
    running = 0
    for first, end, amount in row['schedule']:
        next_running = running + amount
        if first < stop and end > start:
            share = (next_running * net // row['amount']) - (running * net // row['amount'])
            total += allocated(share, first, end, start, stop)
        if end >= stop:
            break
        running = next_running
    return total


def heatmap(expense, start, stop, mode):
    amounts = defaultdict(int)
    for row in expense:
        if mode == 'cash':
            days = {row['day'], *(local_time(item['occurred_at']).date() for item in row['refunds'])}
        elif row['months']:
            start_day = row['day'].replace(day=1)
            stop_day = add_months(start_day, row['months'])
            if row['ended_month']:
                stop_day = parse_day(row['ended_month'])
            first, end = max(start, start_day), min(stop, stop_day)
            days = (first + timedelta(days=index) for index in range((end-first).days))
        else:
            days = (row['day'],)
        for day in days:
            if start <= day < stop:
                amounts[day] += scope_value(row, day, day + timedelta(days=1), mode)
    days = (start + timedelta(days=index) for index in range((stop-start).days))
    return [{'date': day.isoformat(), 'amount': amounts[day]} for day in days]


def starting_balances(db):
    return {row['id']: row['opening'] for row in rows(db, 'SELECT id,opening FROM accounts')}


def cash_events(records):
    for row in records:
        if row['status'] != 'actual' or row['disposal_for']:
            continue
        direction = row['transfer_side'] or (1 if row['direction'] == 'income' else -1)
        yield row['occurred_at'], row['account_id'], direction * row['amount']
        for item in row['refunds']:
            yield item['occurred_at'], row['account_id'], item['amount']


def balances_at(db, stop, records=None):
    balances = starting_balances(db)
    for when, account_id, amount in cash_events(records if records is not None else dataset(db)):
        if when < stop:
            balances[account_id] += amount
    return balances


def reconcile(db, record_id, data):
    need(db, 'accounts', record_id, '账户')
    timestamp, offset = parse_time(data.get('occurred_at'))
    difference = cents(data.get('balance'), zero=True, signed=True) - balances_at(db, timestamp + 1)[record_id]
    if difference:
        save(db, 'transactions', new_id(), dict(direction='income' if difference > 0 else 'expense',
             amount=abs(difference), occurred_at=timestamp, timezone_offset=offset, account_id=record_id,
             status='actual', adjustment=1, platform='system', note='余额校准'))
    return difference


def scoped_rows(records, start, stop, mode, account_id):
    for row in records:
        if row['transfer_side'] == 1:
            continue
        if row['disposal_for'] and mode == 'cash':
            continue
        contribution = scope_value(row, start, stop, mode)
        direct = start <= row['day'] < stop
        if row['months'] and row['status'] == 'actual' and mode == 'amortized':
            direct = any(first < stop and end > start for first, end, _ in row['schedule'])
        if not direct and not contribution:
            continue
        omit = {'schedule', 'source', 'custom'}
        display = {key: value for key, value in row.items() if key not in omit}
        display.update(day=row['day'].isoformat(), local_time=local_time(row['occurred_at']).strftime('%Y-%m-%dT%H:%M:%S'),
                       view_amount=contribution if row['direction'] == 'expense' and row['status'] == 'actual' and not row['adjustment'] else row['amount'],
                       display_transfer_side=1 if row['transfer_side'] and account_id and account_id == row['destination_id'] else row['transfer_side'])
        yield display


def budget(db, data, record_id=None):
    if record_id:
        need(db, 'budgets', record_id, '预算包')
    frequency = choice(data.get('period'), ('month','year','custom'), '预算周期')
    start = parse_day(data.get('start_date'))
    end = parse_day(data.get('end_date')) if frequency == 'custom' else None
    if end and end < start:
        raise Invalid('预算结束日期不能早于开始日期')
    filters = {}
    for key, table in (('category_ids', 'categories'), ('account_ids','accounts'), ('divisions',None)):
        values = data.get(key, [])
        if not isinstance(values, list):
            raise Invalid('预算范围无效')
        for value in values:
            if table:
                need(db, table, value, '预算范围')
            else:
                division_id(db, value)
        filters[key] = json_text(values)
    return save(db, 'budgets', record_id or new_id(), {**filters, 'name': required(data.get('name'), '预算包名称', 40),
                'period': frequency, 'amount': cents(data.get('amount')), 'start_date': start.isoformat(),
                'end_date': end.isoformat() if end else None, 'carry': int(bool(data.get('carry'))),
                'enabled': int(bool(data.get('enabled', True)))})


def roll_budget(db, item, records, catalog, anchor, mode):
    origin = parse_day(item['start_date'])
    if item['period'] == 'custom':
        first, end = origin, parse_day(item['end_date']) + timedelta(days=1)
        if not first <= anchor < end:
            return None
    else:
        first, end = period(item['period'], anchor)
        if end <= origin:
            return None
    scope_categories, scope_divisions, scope_accounts = (set(json.loads(item[key])) for key in ('category_ids','divisions','account_ids'))
    scoped = [row for row in records if row['direction'] == 'expense'
              and (row['budget_id'] == item['id'] if row['budget_id'] else
                   ((not scope_categories or row['category_id'] in scope_categories or catalog.get(row['category_id'],{}).get('parent_id') in scope_categories)
                    and (not scope_divisions or row['division'] in scope_divisions)
                    and (not scope_accounts or row['account_id'] in scope_accounts)))]
    carry = 0
    if item['carry'] and item['period'] != 'custom' and origin < first:
        initial, _ = period(item['period'], origin)
        count = (first.year - initial.year) if item['period'] == 'year' else (first.year - initial.year) * 12 + first.month - initial.month
        carry = count * item['amount'] - sum(scope_value(row, origin, first, mode) for row in scoped)
    effective_start = max(first, origin)
    entries = [(row, scope_value(row, effective_start, end, mode)) for row in scoped]
    used = sum(value for _, value in entries)
    virtual = sum(row['amount'] for row in scoped if row['status'] == 'virtual' and effective_start <= row['day'] < end)
    allowance = item['amount'] + carry
    forecast = None
    current = today()
    if item['period'] == 'month' and first <= current < end:
        prior = [add_months(first, -months) for months in (3, 2, 1, 0)]
        history = defaultdict(lambda: [0,0,0])
        for row in scoped:
            if row['status'] == 'actual':
                for index in range(3):
                    history[row['category_id']][index] += scope_value(row, prior[index], prior[index+1], mode)
        expectation = sum(max(0, median(values)) for values in history.values())
        forecast = used + max(virtual, round(expectation * (end - current - timedelta(days=1)).days / (end - first).days))
    def ranking(key):
        amounts = defaultdict(int)
        for row, value in entries:
            if value > 0 and row[key]:
                amounts[row[key]] += value
        return sorted(amounts.items(), key=lambda item: -item[1])[:5]
    return {**item, 'start': effective_start.isoformat(), 'end': (end - timedelta(days=1)).isoformat(), 'used': used,
            'reserved': virtual, 'carry_amount': carry, 'allowance': allowance, 'remaining': allowance - used - virtual,
            'forecast': forecast, 'category_spending': ranking('category_id'), 'division_spending': ranking('division')}


def trend_intervals(start, stop):
    days = (stop - start).days
    grain = 'year' if days >= 1000 else 'month' if days >= 60 else 'day'
    intervals = []
    first = start
    while first < stop:
        if grain == 'year':
            end, label = first.replace(year=first.year + 1, month=1, day=1), str(first.year)
        elif grain == 'month':
            end, label = add_months(first.replace(day=1), 1), first.strftime('%Y-%m')
        else:
            end, label = first + timedelta(days=1), first.isoformat()
        end = min(end, stop)
        intervals.append((first, end, label))
        first = end
    return grain, intervals


def chart_series(db, intervals, expense, balance_records, cats, mode, *, adaptive):
    result = []
    events = iter(sorted(cash_events(balance_records)))
    event = next(events, None)
    balances = starting_balances(db)
    for first, end, label in intervals:
        by_division, by_category = defaultdict(int), defaultdict(int)
        for row in expense:
            amount = scope_value(row, first, end, mode)
            if amount:
                by_division[row['division'] or UNASSIGNED_DIVISION] += amount
                target = cats.get(row['category_id'], {})
                by_category[target.get('parent_id') or row['category_id']] += amount
        cutoff = midnight(end)
        while event and event[0] < cutoff:
            _, account_id, amount = event
            balances[account_id] += amount
            event = next(events, None)
        point = {'amount': sum(by_division.values()), 'divisions': dict(by_division),
                 'categories': dict(by_category), 'balances': dict(balances)}
        if adaptive:
            point.update(label=label, start=first.isoformat(), end=(end - timedelta(days=1)).isoformat(),
                         balance_total=sum(balances.values()))
        else:
            point['month'] = label
        result.append(point)
    return result


def overview(db, query):
    anchor = parse_day(query['anchor']) if query.get('anchor') else today()
    start, stop = period(query.get('view', 'month'), anchor, query.get('start'), query.get('end'))
    visible_anchor = min(anchor, stop - timedelta(days=1)) if query.get('view') != 'custom' else stop - timedelta(days=1)
    mode = choice(query.get('mode', 'amortized'), ('amortized', 'cash'), '统计口径')
    cats = {row['id']: row for row in categories(db)}
    records = dataset(db)
    scoped = filtered(records, cats, query)
    expense = [row for row in scoped if row['direction'] == 'expense' and row['status'] == 'actual' and not row['adjustment']]
    income = sum(row['amount'] for row in scoped if row['direction'] == 'income' and row['status'] == 'actual'
                 and not row['adjustment'] and start <= row['day'] < stop)
    values = [(row, scope_value(row, start, stop, mode)) for row in expense]
    category_totals, division_totals, merchants = defaultdict(int), defaultdict(int), defaultdict(int)
    for row, amount in values:
        if amount:
            category_totals[row['category_id']] += amount
            division_totals[row['division'] or UNASSIGNED_DIVISION] += amount
            if row['merchant']:
                merchants[row['merchant']] += amount
    adaptive = query.get('charts') == 'adaptive'
    if adaptive:
        grain, intervals = trend_intervals(start, stop)
    else:
        grain = 'month'
        current_month = visible_anchor.replace(day=1)
        months = (add_months(current_month, delta) for delta in range(-11, 1))
        intervals = [(first, add_months(first, 1), first.strftime('%Y-%m')) for first in months]
    series = chart_series(db, intervals, expense, records if adaptive else scoped, cats, mode, adaptive=adaptive)
    heat = heatmap(expense, max(start, stop - timedelta(days=366)), stop, mode) if query.get('charts') == '1' else []
    packs = [report for item in rows(db, 'SELECT * FROM budgets WHERE enabled=1 ORDER BY created_seq')
             if (report := roll_budget(db, item, scoped, cats, visible_anchor, mode)) is not None]
    tx = []
    transaction_count = 0
    if query.get('transactions') != '0':
        limit = number(query['limit'], 1, 100) if query.get('limit') else None
        offset = number(query['offset'], 0, 1_000_000) if query.get('offset') else 0
        for display in scoped_rows(scoped, start, stop, mode, query.get('account_id')):
            if transaction_count >= offset and (limit is None or len(tx) < limit):
                tx.append(display)
            transaction_count += 1
    spent = sum(value for _, value in values)
    previous_start = start - (stop - start)
    if query.get('view', 'month') == 'month':
        previous_start = add_months(start, -1)
    elif query.get('view') == 'year':
        previous_start = add_months(start, -12)
    return {
        'range': [start.isoformat(), (stop - timedelta(days=1)).isoformat()], 'expense': spent, 'income': income,
        'self_paid': sum(scope_value(row, start, stop, mode, self_paid=True) for row in expense),
        'category_totals': dict(category_totals), 'division_totals': dict(division_totals), 'series': series,
        'trend_grain': grain, 'heat': heat,
        'merchants': sorted(merchants.items(), key=lambda item: -item[1])[:10], 'budgets': packs, 'transactions': tx,
        'transaction_count': transaction_count,
        'prior_period': sum(scope_value(row, previous_start, start, mode) for row in expense),
        'prior_year': sum(scope_value(row, add_months(start,-12), add_months(stop,-12), mode) for row in expense),
        'daily_average': round(spent / (stop - start).days),
    }
