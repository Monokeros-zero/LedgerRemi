import csv
import io
import json
import secrets
import tempfile
import time
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from remi.__main__ import default_data_dir
from remi.domain import SCHEMA_VERSION, UNASSIGNED_DIVISION, add_months, parse_time, today
from remi.ledger import connect, migrate, migrate_catalog_icons, rule_catalog
from remi.vault import EXPORT_MAGIC, derive, seal, unseal
from remi.web import create_app


class LaunchTests(unittest.TestCase):
    def test_default_data_dir_preserves_existing_ledger(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'LOCALAPPDATA': directory}):
            current = Path(directory) / 'Remi'
            legacy = Path(directory) / 'NoteMoney'
            self.assertEqual(default_data_dir(), current)
            legacy.mkdir()
            (legacy / 'ledger.nm').touch()
            self.assertEqual(default_data_dir(), legacy)
            current.mkdir()
            (current / 'ledger.nm').touch()
            self.assertEqual(default_data_dir(), current)


    def test_serves_local_flutter_build_with_isolated_assets(self):
        with tempfile.TemporaryDirectory() as directory, patch('remi.web.FLUTTER_WEB', Path(directory)):
            root = Path(directory)
            app = create_app()
            self.addCleanup(app.extensions['vault'].close)
            client = app.test_client()

            with client.get('/') as fallback:
                self.assertIn(b'/static/app.js', fallback.data)
                self.assertIn("base-uri 'none'", fallback.headers['Content-Security-Policy'])

            (root / 'index.html').write_text('<base href="/ui/"><script src="flutter_bootstrap.js"></script>')
            (root / 'flutter_bootstrap.js').write_text('/* flutter */')
            self.assertEqual(client.get('/ui/flutter_bootstrap.js').status_code, 404)
            (root / '.remi-ready').touch()
            with client.get('/') as flutter:
                self.assertEqual(flutter.status_code, 200)
                self.assertIn(b'<base href="/ui/">', flutter.data)
                policy = flutter.headers['Content-Security-Policy']
                self.assertIn("script-src 'self' 'wasm-unsafe-eval'", policy)
                self.assertIn("base-uri 'self'", policy)
            with client.get('/ui/flutter_bootstrap.js') as asset:
                self.assertEqual(asset.data, b'/* flutter */')
            self.assertEqual(client.get('/ui/.remi-ready').status_code, 404)
            self.assertEqual(client.get('/ui/../../requirements.txt').status_code, 404)
            self.assertEqual(client.get('/api/status').get_json()['configured'], False)

    def test_v5_account_mappings_join_existing_merchant_rules(self):
        db = connect()
        self.addCleanup(db.close)
        source = Path(__file__).parents[1] / 'remi'
        db.executescript((source / 'schema.sql').read_text(encoding='utf-8'))
        db.execute("INSERT INTO owner VALUES(1,'旧账本')")
        db.execute("INSERT INTO ledger VALUES(1,1,'legacy-device')")
        migrate_catalog_icons(db)
        for migration in ('003_independent_divisions.sql', '004_import_sources.sql', '005_account_import_mappings.sql'):
            db.executescript((source / 'migrations' / migration).read_text(encoding='utf-8'))
        db.execute('PRAGMA user_version = 5')
        db.execute("INSERT INTO accounts(id,name,type,opening,import_mappings) VALUES('legacy','微信','第三方支付',0,?)",
                   (json.dumps([{'original_category': '商户消费', 'division': '提升'}]),))
        db.execute("INSERT INTO rules(id,pattern,mode,priority,division) VALUES('old-rule','咖啡','contains',9,'基本')")

        self.assertTrue(migrate(db))
        self.assertFalse(migrate(db))
        merchant, imported = rule_catalog(db)
        self.assertEqual((merchant['id'], merchant['account_id'], merchant['division']), ('old-rule', None, '基本'))
        self.assertEqual((imported['account_id'], imported['import_conditions'], imported['division']),
                         ('legacy', {'original_category': '商户消费'}, '提升'))
        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], SCHEMA_VERSION)


class WebTests(unittest.TestCase):
    password = 'test-password'

    def setUp(self):
        self.app = create_app()
        self.client = self.app.test_client()
        response = self.client.post('/api/setup', json={'username':'测试', 'password':self.password})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.headers = {'X-Remi-Session':response.get_json()['token']}
        self.addCleanup(self.app.extensions['vault'].close)

    def call(self, method, path, data=None, status=200, **kwargs):
        response = self.client.open('/api' + path, method=method, headers=self.headers, json=data, **kwargs)
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json() if response.is_json else response

    def overview(self, anchor='2025-01-01', **query):
        return self.call('GET','/overview',query_string={'anchor':anchor,**query})

    def add_transaction(self, **changes):
        return self.call('POST','/transactions',{'amount':'35.00','occurred_at':'2025-01-12T10:30:00','direction':'expense',
             'account_id':'account-0','merchant':'本地餐厅',**changes},status=201)['id']

    def test_shared_fixture_and_cash_flow(self):
        fixture = json.loads((Path(__file__).parent/'fixtures'/'ledger-v1.json').read_text(encoding='utf-8'))
        refs = {}
        for item in fixture['operations']:
            status = 201 if item['path']=='/transactions' else 200
            result = self.call('POST', item['path'].format(**refs), item['body'], status=status)
            refs[item['ref']] = result.get('id')
        for item in fixture['expect']:
            self.assertEqual(self.overview(item['month'])['expense'],item['net_expense'])
        self.assertEqual(self.overview(mode='cash')['expense'],1001)
        self.assertEqual(self.overview('2025-02-01',mode='cash')['expense'],-100)
        self.assertEqual(self.overview('2025-01-01',view='week')['range'],['2024-12-30','2025-01-05'])
        accounts = self.call('GET','/bootstrap')['accounts']
        self.assertEqual({item['id']:item['balance'] for item in accounts if item['id'] in fixture['balances']},fixture['balances'])
        receipt = self.overview(account_id='account-2')['transactions'][0]
        self.assertEqual(receipt['display_transfer_side'],1)
        self.call('DELETE',f"/transactions/{refs['transfer']}")
        self.assertEqual(self.overview(account_id='account-2')['transactions'],[])
        self.assertEqual(self.call('GET','/bootstrap')['accounts'][2]['balance'],0)

    def test_batch_refunds_reimbursement_and_reconciliation(self):
        expense = self.add_transaction(reimbursement='eligible', category_id='category-expense-0-0')
        income = self.add_transaction(direction='income',amount='10',merchant='公司')
        self.call('POST',f'/transactions/{expense}/refund',{'amount':'5','occurred_at':'2025-01-14'})
        self.call('POST',f'/transactions/{expense}/refund',{'amount':'2','occurred_at':'2025-01-15'})
        self.call('POST',f'/transactions/{expense}/reimbursement',{'income_id':income})
        self.assertEqual(self.overview()['self_paid'],1800)
        self.call('POST','/transactions/batch',{'ids':[expense,income],'category_id':'category-expense-1'},status=400)
        self.assertEqual(len(self.overview(category_id='category-expense-0')['transactions']),1)
        self.call('POST','/transactions/batch',{'ids':[expense],'division':'提升','account_id':'account-1'})
        self.assertEqual(self.overview(division='提升',account_id='account-1')['expense'],2800)
        self.call('POST','/accounts/account-1/reconcile',{'balance':'100','occurred_at':'2025-01-31'})
        self.assertEqual(self.call('GET','/bootstrap')['accounts'][1]['balance'],10000)
        self.assertEqual(self.overview()['expense'],2800)

    def test_custom_amortization_and_disposal(self):
        item = self.add_transaction(amount='100.01',months=3,custom_amounts=['10','20'])
        self.assertEqual(self.overview()['expense'],1000)
        self.assertEqual(self.overview('2025-02-01')['expense'],2000)
        self.call('POST',f'/transactions/{item}/dispose',{'date':'2025-02-07'})
        self.assertEqual(self.overview('2025-02-01')['expense'],9001)
        self.assertEqual(self.overview('2025-02-01',mode='cash')['expense'],0)
        self.assertEqual(self.overview('2025-03-01')['expense'],0)
        self.assertEqual(self.call('GET','/bootstrap')['accounts'][0]['balance'],-10001)

    def test_paged_history_and_daily_totals(self):
        for day in range(1, 5):
            self.add_transaction(amount='1.01',occurred_at=f'2025-01-{day:02d}')
        result = self.overview(charts='1',limit='2',offset='2')
        self.assertEqual(result['transaction_count'],4)
        self.assertEqual([item['day'] for item in result['transactions']],['2025-01-02','2025-01-01'])
        self.assertEqual(sum(item['amount'] for item in result['heat']),result['expense'])
        self.assertEqual(self.overview(transactions='0')['transactions'],[])

    def test_budgets_roll_forward_and_confirm(self):
        start = '2025-01-01'
        for name, carry in [('结转',True),('独立',False)]:
            self.call('POST','/catalog/budgets',{'name':name,'amount':'100','period':'month','start_date':start,'carry':carry})
        self.add_transaction(amount='40')
        future = add_months(today().replace(day=1), 1)
        planned = self.add_transaction(status='virtual',amount='15.01',occurred_at=future.isoformat(),recurrence='month')
        packs = self.overview('2025-02-01')['budgets']
        self.assertEqual([budget['allowance'] for budget in packs],[16000,10000])
        reserved = self.overview(future.isoformat())
        self.assertTrue(all(item['reserved']==1501 for item in reserved['budgets']))
        self.call('POST',f'/transactions/{planned}/confirm',{})
        self.call('POST',f'/transactions/{planned}/confirm',{},status=400)
        self.assertEqual(self.overview(future.isoformat())['expense'],1501)
        next_report = self.overview(add_months(future,1).isoformat())
        self.assertEqual(next_report['transactions'][0]['recurrence_parent'],planned)
        self.assertEqual(next_report['budgets'][0]['reserved'],1501)

    def test_overview_trend_uses_the_selected_range_and_granularity_thresholds(self):
        start = date(2024, 1, 15)
        for days, grain in [(59, 'day'), (60, 'month'), (999, 'month'), (1000, 'year')]:
            end = start + timedelta(days=days - 1)
            report = self.overview(view='custom', start=start.isoformat(), end=end.isoformat(), charts='adaptive')
            points = report['series']
            self.assertEqual(report['trend_grain'], grain)
            self.assertEqual((points[0]['start'], points[-1]['end']), (start.isoformat(), end.isoformat()))
            self.assertEqual(report['heat'], [])
            if grain == 'day':
                self.assertEqual(len(points), 59)
            elif grain == 'month':
                self.assertEqual(points[0]['end'], '2024-01-31')
            else:
                self.assertEqual([point['label'] for point in points], ['2024', '2025', '2026'])
        for view, grain, count in [('week', 'day', 7), ('month', 'day', 31), ('year', 'month', 12)]:
            report = self.overview('2025-01-08', view=view, charts='adaptive')
            self.assertEqual((report['trend_grain'], len(report['series'])), (grain, count))
            self.assertEqual([report['series'][0]['start'], report['series'][-1]['end']], report['range'])

    def test_overview_balance_uses_all_cash_events_while_expense_respects_account_filter(self):
        self.add_transaction(direction='income', amount='100', occurred_at='2025-01-05')
        self.add_transaction(direction='transfer', amount='20', occurred_at='2025-01-06', destination_id='account-1')
        expense = self.add_transaction(amount='15', account_id='account-1', occurred_at='2025-01-08')
        self.call('POST', f'/transactions/{expense}/refund', {'amount': '5', 'occurred_at': '2025-01-10'})
        report = self.overview('2025-01-08', view='week', account_id='account-1', charts='adaptive', mode='cash')
        self.assertEqual(report['range'], ['2025-01-06', '2025-01-12'])
        self.assertEqual(sum(point['amount'] for point in report['series']), report['expense'])
        self.assertEqual([point['amount'] for point in report['series']], [0, 0, 1500, 0, -500, 0, 0])
        self.assertEqual([point['balance_total'] for point in report['series']], [10000, 10000, 8500, 8500, 9000, 9000, 9000])
        self.assertEqual((report['series'][-1]['balances']['account-0'], report['series'][-1]['balances']['account-1']), (8000, 1000))

    def preview(self, name, contents, settings=None):
        response = self.client.post('/api/import/preview', headers=self.headers, data={
            'file':(io.BytesIO(contents),name),'settings':json.dumps(settings or {}),
        })
        self.assertEqual(response.status_code,200,response.get_json())
        return response.get_json()

    def test_platform_imports_and_review(self):
        original = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额,交易单号\n'
                    '2025-01-01 10:30:00,餐饮美食,同一商户,支出,30,ali-1\n').encode()
        meta = self.preview('alipay.csv', original)
        self.call('POST', '/import/commit', {'preview_id': meta['preview_id']})
        wx = ('微信支付账单\n' + '\n'*15 + '交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注\n'
              '2025-01-01 10:30:00,商户消费,同一商户,套餐,支出,¥30,零钱,支付成功,wx-1\t,,\n'
              '2025-01-15 10:30:00,商户消费,连锁店,套餐,支出,¥20,零钱,支付成功,wx-2\t,,').encode('utf-8-sig')
        meta = self.preview('wechat.csv',wx)
        self.assertEqual(meta['header_line'],17)
        self.assertEqual(meta['counts'],{'new':1,'duplicate':0,'pending':1})
        first = self.call('POST','/import/commit',{'preview_id':meta['preview_id']})
        self.assertEqual((first['new'],first['pending']),(1,1))
        pending = self.call('GET','/import/history')['pending'][0]
        self.call('POST',f"/import/pending/{pending['id']}",{'decision':'same','transaction_id':pending['candidates'][0]['id']})
        self.assertEqual(self.preview('wechat.csv',wx)['counts']['duplicate'],2)
        ali = ('支付宝账单\n'+'\n'*9+'交易时间,交易分类,交易对方,对方账号,商品说明,收/支,金额,收/付款方式,交易状态\n'
               '2025-01-04 10:00:00,餐饮,商户,,点餐,支出,40,余额,交易成功\n'
               '2025-01-04 15:00:00,转账,储蓄卡,,转入,不计收支,77,余额,交易成功').encode('gb18030')
        meta = self.preview('alipay.csv',ali)
        self.assertEqual((meta['encoding'],meta['header_line']),('gb18030',11))
        self.call('POST','/import/commit',{'preview_id':meta['preview_id']})
        self.assertEqual(self.preview('alipay.csv',ali)['counts']['duplicate'],2)
        jd = ('京东白条账单\n'+'\n'*20+'交易时间,交易订单号,交易类型,交易对方,金额,备注,交易状态,列八,列九,列十,列十一\n'
              '2025-01-09 10:00:00,ABC,消费,甲,已全额退款454.49,,已退款,,,,\n'
              '2025-01-10 10:00:00,ABC,消费,乙,200(已退款20),,部分退款,,,,').encode('utf-8-sig')
        meta = self.preview('jd.csv',jd)
        self.assertEqual(meta['header_line'],22)
        self.assertEqual(meta['samples'][0]['record']['returned'],45449)
        self.assertEqual(meta['samples'][1]['record']['returned'],2000)
        self.call('POST','/import/commit',{'preview_id':meta['preview_id']})
        result = self.overview()
        self.assertEqual(result['expense'],27000)
        self.assertTrue(any(row['status']=='excluded' for row in result['transactions']))
        self.assertEqual(self.preview('jd.csv',jd)['counts']['duplicate'],2)

    def test_preview_bulk_classification_is_applied_to_selected_rows_only(self):
        content = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额\n' + '\n'.join(
            f'2025-01-{day:02} 12:00:00,餐饮美食,食堂,支出,{day}' for day in range(1, 28)
        )).encode('utf-8-sig')
        meta = self.preview('alipay.csv', content)
        token = meta['preview_id']
        path = f'/import/preview/{token}'
        first = self.call('GET', path)
        self.assertEqual((first['page'], first['pages'], first['total']), (1, 2, 27))
        row = first['items'][0]['record']
        self.assertEqual((row['original_category'], row['original_direction'], row['category_id'], row['division']),
                         ('餐饮美食', '支出', 'category-expense-0', '基本'))
        second = self.call('GET', path, query_string={'page': 2})
        self.assertEqual(len(second['items']), 2)
        line = second['items'][-1]['record']['source_line']
        data = {'lines': [row['source_line'], line], 'category_id': 'category-expense-1', 'division': None, 'page': 2}
        self.call('POST', path + '/classification', {**data, 'lines': [row['source_line'], 200]}, status=400)
        self.call('POST', path + '/classification', {**data, 'category_id': 'category-income-0'}, status=400)
        self.assertEqual(self.call('GET', path)['items'][0]['record'], row)
        updated = self.call('POST', path + '/classification', data)['items'][-1]['record']
        self.assertEqual((updated['category_id'], updated['division'], updated['original_category']),
                         ('category-expense-1', None, '餐饮美食'))
        self.assertEqual(self.overview()['transactions'], [])
        self.call('POST','/import/commit', {'preview_id': token})
        records = {item['source_line']: item for item in self.overview()['transactions']}
        self.assertEqual((records[row['source_line']]['category_id'], records[row['source_line']]['division']),
                         ('category-expense-1', None))
        self.assertEqual(records[row['source_line'] + 1]['category_id'], 'category-expense-0')
        self.assertEqual(records[line]['category_id'], 'category-expense-1')
        repeat = self.preview('alipay.csv', content)
        self.call('POST', f"/import/preview/{repeat['preview_id']}/classification", data, status=400)

    def test_import_mappings_are_account_specific_and_keep_source_identity(self):
        content = ('交易日期,分类,收支类型,原始划分,金额\n'
                   '2025-01-18 17:00:00,餐饮美食,支出,随餐,39.90\n').encode('utf-8-sig')
        settings = {
            'platform': '导入测试',
            'mapping': {'occurred_at': 0, 'category': 1, 'direction': 2, 'source_division': 3, 'amount': 4},
            'account_id': 'account-0',
        }
        initial = self.preview('example.csv', content, settings)
        self.call('POST', '/import/commit', {'preview_id': initial['preview_id']})
        current = {'rules': [
            {'original_division': '随餐', 'division': '提升'},
            {'original_direction': '支出', 'direction': 'income'},
            {'original_category': '餐饮美食', 'original_division': '随餐', 'category_id': 'category-income-2', 'division': None},
        ]}
        self.call('PUT', '/import/mappings/account-0', current)
        self.call('PUT', '/import/mappings/account-1', {'rules': [
            {'original_category': '餐饮美食', 'category_id': 'category-expense-1', 'division': '溢价'},
        ]})
        self.call('PUT', '/import/mappings/account-0', {'rules': [
            {'original_direction': '支出', 'direction': 'income', 'category_id': 'category-expense-0'},
        ]}, status=400)
        mapped = self.preview('example.csv', content, settings)
        row = mapped['samples'][0]['record']
        self.assertEqual((row['direction'], row['original_direction'], row['category_id'], row['division']),
                         ('income', '支出', 'category-income-2', None))
        self.assertEqual(mapped['counts']['duplicate'], 1)
        self.call('POST', '/import/commit', {'preview_id': mapped['preview_id']})
        transaction = self.overview()['transactions'][0]
        self.assertEqual((transaction['direction'], transaction['category_id']), ('expense', 'category-expense-0'))
        alternate = self.preview('example.csv', content, {**settings, 'account_id': 'account-1'})
        row = alternate['samples'][0]['record']
        self.assertEqual((row['direction'], row['category_id'], row['division']), ('expense', 'category-expense-1', '溢价'))
        fresh = self.preview('example.csv', content.replace(b'39.90', b'50.00'), settings)
        self.call('POST', '/import/commit', {'preview_id': fresh['preview_id']})
        income = next(row for row in self.overview()['transactions'] if row['direction'] == 'income')
        self.assertEqual((income['account_id'], income['category_id'], income['division']), ('account-0', 'category-income-2', None))

    def test_duplicate_review_can_keep_imported_or_both_records(self):
        old_bill = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额,交易单号\n'
                    '2025-01-04 10:00:00,餐饮美食,原始商户,支出,30,ali-1\n'
                    '2025-01-15 10:30:00,餐饮美食,旧记录,支出,20,ali-2\n').encode()
        new_bill = ('微信支付账单\n交易时间,交易类型,交易对方,收/支,金额,交易单号\n'
                    '2025-01-04 10:00:00,商户消费,账单商户,支出,30,wx-1\n'
                    '2025-01-15 10:30:00,商户消费,新记录,支出,20,wx-2\n').encode()
        for file, content in [('alipay.csv', old_bill), ('wechat.csv', new_bill)]:
            meta = self.preview(file, content)
            self.call('POST', '/import/commit', {'preview_id': meta['preview_id']})
        first, second = self.call('GET', '/import/history')['pending']
        candidate, = first['candidates']
        self.assertEqual((candidate['merchant'], candidate['account_id'], candidate['category_id']),
                         ('原始商户', 'account-2', 'category-expense-0'))
        self.assertEqual(candidate['direction'], 'expense')
        record_id = candidate['id']
        path = f"/import/pending/{first['id']}"
        decision = {'decision': 'same', 'keep': 'imported', 'transaction_id': record_id,
                    'candidate_revision': candidate['modified_seq']}
        self.call('POST', f'/transactions/{record_id}/refund', {'amount': '5', 'occurred_at': '2025-01-05'})
        self.call('POST', '/transactions/batch', {'ids': [record_id], 'division': '溢价'})
        self.call('POST', path, decision, status=400)
        current = self.call('GET', '/import/history')['pending'][0]['candidates'][0]
        self.assertEqual(current['division'], '溢价')
        decision['candidate_revision'] = current['modified_seq']
        self.assertEqual(self.call('POST', path, decision)['id'], record_id)
        self.call('POST', f"/import/pending/{second['id']}", {'decision': 'distinct'})
        self.assertEqual(self.call('GET', '/import/history')['pending'], [])
        transactions = self.overview()['transactions']
        self.assertEqual(len(transactions), 3)
        saved = next(item for item in transactions if item['id'] == record_id)
        self.assertEqual((saved['merchant'], saved['account_id'], saved['amount'], saved['refund_total']),
                         ('账单商户', 'account-1', 3000, 500))
        sources = self.call('GET', f'/transactions/{record_id}/sources')['sources']
        self.assertEqual({source['platform'] for source in sources}, {'alipay', 'wechat'})
        self.assertEqual(self.preview('alipay.csv', old_bill)['counts']['duplicate'], 2)
        self.assertEqual(self.preview('wechat.csv', new_bill)['counts']['duplicate'], 2)

    def test_unnumbered_bill_uses_original_second_amount_and_direction_after_edits(self):
        original = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额\n'
                    '2025-01-04 12:20:06,餐饮美食,原商户,支出,24.00\n').encode()
        meta = self.preview('alipay.csv', original)
        self.call('POST', '/import/commit', {'preview_id': meta['preview_id']})
        record_id = self.overview()['transactions'][0]['id']
        self.call('PUT', f'/transactions/{record_id}', {
            'direction': 'income', 'amount': '99', 'occurred_at': '2025-01-05T18:00:00',
            'merchant': '编辑后的商户', 'account_id': 'account-0', 'category_id': 'category-income-0',
        })
        with self.app.extensions['vault'].lock:
            db = self.app.extensions['vault'].db
            db.execute('DROP TABLE import_identities')
            db.execute('PRAGMA user_version = 6')
            self.assertTrue(migrate(db))

        second = ('微信支付账单\n交易时间,交易类型,交易对方,收/支,金额\n'
                  '2025-01-04 12:20:06,商户消费,另一商户,支出,24.00\n'
                  '2025-01-04 12:20:06,商户消费,同一秒不同金额,支出,23.99\n'
                  '2025-01-04 12:20:05,商户消费,不同秒,支出,24.00\n'
                  '2025-01-04 12:20:06,商户消费,不同方向,收入,24.00\n'
                  '2025-01-04 12:17:25,商户消费,拼多多,支出,23.78\n'
                  '2025-01-04 12:20:05,商户消费,批内重复不同商户,支出,24.00\n').encode()
        meta = self.preview('wechat.csv', second)
        self.assertEqual([row['result'] for row in meta['samples']], ['duplicate', 'new', 'new', 'new', 'new', 'duplicate'])
        report = self.call('POST', '/import/commit', {'preview_id': meta['preview_id']})
        self.assertEqual((report['new'], report['duplicate'], report['pending']), (4, 2, 0))
        saved = next(row for row in self.overview()['transactions'] if row['id'] == record_id)
        self.assertEqual((saved['merchant'], saved['direction'], saved['amount'], saved['account_id']),
                         ('编辑后的商户', 'income', 9900, 'account-0'))
        sources = self.call('GET', f'/transactions/{record_id}/sources')['sources']
        self.assertEqual({source['platform'] for source in sources}, {'alipay', 'wechat'})
        self.assertEqual(self.preview('alipay.csv', original)['counts']['duplicate'], 1)

        numbered = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额,交易单号\n'
                    '2025-01-04 12:20:06,餐饮美食,新商户名,支出,24.00,ali-1\n'
                    '2025-01-04 12:20:06,餐饮美食,原商户,支出,24.00,ali-2\n').encode()
        meta = self.preview('alipay.csv', numbered)
        self.assertEqual([row['result'] for row in meta['samples']], ['duplicate', 'new'])
        report = self.call('POST', '/import/commit', {'preview_id': meta['preview_id']})
        self.assertEqual((report['duplicate'], report['new']), (1, 1))
        self.assertEqual(self.preview('alipay.csv', numbered)['counts']['duplicate'], 2)

    def test_preview_saves_one_scoped_rule_and_can_commit_without_reupload(self):
        content = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额\n'
                   '2025-01-01 12:00:00,餐饮美食,公司食堂,支出,10\n'
                   '2025-01-02 12:00:00,餐饮美食,其他店,支出,20\n'
                   '2025-01-03 12:00:00,餐饮美食,食堂,收入,30\n' + '\n'.join(
                       f'2025-01-{day:02} 12:00:00,餐饮美食,食堂,支出,{day}' for day in range(4, 29)
                   )).encode('utf-8-sig')
        meta = self.preview('alipay.csv', content)
        path = f"/import/preview/{meta['preview_id']}"
        first = self.call('GET', path)
        line = first['items'][0]['record']['source_line']
        data = {'line': line, 'match_fields': ['original_direction'], 'account_specific': True,
                'pattern': '食堂', 'mode': 'contains',
                'category_id': 'category-expense-1', 'division': None, 'apply_all': True}
        self.call('POST', path + '/mapping', {**data, 'category_id': 'category-income-0'}, status=400)
        self.assertEqual(self.call('GET', '/catalog/rules')['rules'], [])
        result = self.call('POST', path + '/mapping', data)
        self.assertEqual(result['updated'], 26)
        saved, = result['rules']
        self.assertEqual((saved['account_id'], saved['pattern'], saved['mode']), ('account-2', '食堂', 'contains'))
        first = result['preview']['items']
        self.assertEqual(first[0]['record']['category_id'], 'category-expense-1')
        self.assertIsNone(first[0]['record']['division'])
        self.assertEqual(first[1]['record']['category_id'], 'category-expense-0')
        self.assertEqual(first[2]['record']['direction'], 'income')
        self.assertEqual(self.call('GET', path, query_string={'page': 2})['items'][-1]['record']['category_id'],
                         'category-expense-1')
        result = self.call('POST', path + '/mapping', {**data, 'category_id': 'category-expense-2'})
        self.assertEqual([item['id'] for item in result['rules']], [saved['id']])
        self.assertEqual(result['rules'][0]['category_id'], 'category-expense-2')
        report = self.call('POST', '/import/commit', {'preview_id': meta['preview_id']})
        self.assertEqual(report['new'], 28)
        next_import = self.preview('alipay.csv', content)
        self.assertEqual(next_import['counts']['duplicate'], 28)
        self.assertEqual(next_import['samples'][0]['record']['category_id'], 'category-expense-2')
        other_account = self.preview('alipay.csv', content, {'account_id': 'account-1'})
        self.assertEqual(other_account['samples'][0]['record']['category_id'], 'category-expense-0')

    def test_preview_saves_global_rules_with_regex_or_without_merchant_condition(self):
        content = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额\n'
                   '2025-01-01 12:00:00,餐饮美食,咖啡A店,支出,10\n'
                   '2025-01-02 12:00:00,餐饮美食,奶茶店,支出,20\n'
                   '2025-01-03 12:00:00,餐饮美食,咖啡B店,支出,30\n'
                   '2025-01-04 12:00:00,餐饮美食,,支出,40\n').encode('utf-8-sig')
        meta = self.preview('alipay.csv', content)
        self.assertTrue(meta['can_configure_preview_mapping'])
        path = f"/import/preview/{meta['preview_id']}/mapping"
        first, second, *_ = (item['record'] for item in meta['samples'])
        data = {'line': first['source_line'], 'category_id': 'category-expense-1', 'mode': 'regex', 'apply_all': True}
        for invalid in ('[', '^奶茶'):
            self.call('POST', path, {**data, 'pattern': invalid}, status=400)
        self.assertEqual(self.call('GET', '/catalog/rules')['rules'], [])

        result = self.call('POST', path, {**data, 'pattern': '^咖啡[AB]店$'})
        saved, = result['rules']
        self.assertEqual((saved['account_id'], saved['mode'], result['updated']), (None, 'regex', 2))

        result = self.call('POST', path, {**data, 'line': second['source_line'],
                                          'pattern': '  ', 'account_specific': False, 'category_id': 'category-expense-2'})
        blank, = [rule for rule in result['rules'] if not rule['pattern']]
        self.assertIsNone(blank['account_id'])
        self.assertEqual(result['updated'], 2)
        other = self.preview('alipay.csv', content, {'account_id': 'account-1'})
        expected = ['category-expense-1', 'category-expense-2', 'category-expense-1', 'category-expense-2']
        self.assertEqual([item['record']['category_id'] for item in other['samples']], expected)

    def test_merchant_rule_can_be_global_or_scoped_to_account(self):
        base = {'pattern': '咖啡', 'mode': 'contains', 'category_id': 'category-expense-1'}
        global_id = self.call('POST', '/catalog/rules', base)['id']
        scoped_id = self.call('POST', '/catalog/rules', {
            **base, 'category_id': 'category-expense-2', 'account_id': 'account-1',
        })['id']
        for account, expected in [('account-1', 'category-expense-2'), ('account-2', 'category-expense-1')]:
            defaults = self.call('GET', '/defaults', query_string={'account_id': account, 'merchant': '咖啡豆'})
            self.assertEqual(defaults['category_id'], expected)
            self.call('POST', '/transactions', {
                'occurred_at': '2025-01-05', 'amount': '12', 'direction': 'expense',
                'account_id': account, 'merchant': '咖啡豆',
            }, status=201)
        source = ('微信支付账单\n交易时间,交易类型,交易对方,收/支,金额\n'
                  '2025-01-13 14:00:00,商户消费,咖啡豆,支出,10\n').encode()
        self.assertEqual(self.preview('wx.csv', source)['samples'][0]['record']['category_id'], 'category-expense-2')
        deleted = self.call('DELETE', f'/catalog/rules/{scoped_id}')
        self.assertEqual([item['id'] for item in deleted['rules']], [global_id])
        self.call('POST', '/rules/replay', {})
        self.assertTrue(all(row['category_id'] == 'category-expense-1' for row in self.overview()['transactions']))

    def test_custom_excel_and_replay(self):
        self.call('POST','/catalog/rules',{'pattern':'咖啡','mode':'contains','division':'溢价','priority':9})
        document = Workbook()
        document.active.append(['对方','备注','入账日期','实际费用'])
        document.active.append(['咖啡店','拿铁','2025-01-20','12.50'])
        buffer = io.BytesIO()
        document.save(buffer)
        content = buffer.getvalue()
        self.assertTrue(self.preview('other.xlsx',content)['needs_mapping'])
        mapped = self.preview('other.xlsx',content,{'mapping':{'merchant':0,'note':1,'occurred_at':2,'amount':3},
                              'platform':'本地平台','default_direction':'expense','save_template':True})
        self.call('POST','/import/commit',{'preview_id':mapped['preview_id']})
        self.assertEqual(self.preview('other.xlsx',content)['counts']['duplicate'],1)
        item = self.overview()['transactions'][0]
        self.assertEqual(item['division'],'溢价')
        self.call('POST','/catalog/rules',{'pattern':'咖啡','mode':'contains','division':'提升','priority':99})
        run = self.call('POST','/rules/replay',{})
        self.assertEqual(self.overview()['transactions'][0]['division'],'提升')
        self.call('POST',f"/rules/{run['id']}/undo",{})
        self.assertEqual(self.overview()['transactions'][0]['division'],'溢价')

    def test_mapping_samples_and_unmatched_cells_survive_import_and_export(self):
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(['Transaction Date','Total','Flow','商品','账户','附加','附加',''])
        original = ['2025-01-21 12:00:00','12.50','支出','一份午餐','来源钱包','第一项','第二项','空标题字段','多出的列']
        writer.writerow(original)
        writer.writerow([*original[:5], '另一个值\n第二行'])
        content = output.getvalue().encode()
        raw = self.preview('generic.csv',content,{'custom':True})
        self.assertTrue(raw['needs_mapping'])
        self.assertEqual(raw['sample_rows'][0],{'line':2,'cells':original})
        self.assertEqual(raw['sample_rows'][1]['cells'][5],'另一个值\n第二行')
        self.assertEqual(raw['headers'][-3:],['附加','',''])
        self.assertIn('payment_method',{field['key'] for field in raw['fields']})

        mapping = {'occurred_at':0,'amount':1,'direction':2,'description':3}
        meta = self.preview('generic.csv',content,{'mapping':mapping,'platform':'我的账单','save_template':True})
        report = self.call('POST','/import/commit',{'preview_id':meta['preview_id']})
        self.assertEqual((report['new'],report['duplicate'],report['enriched']),(1,1,1))
        flow = self.overview()['transactions'][0]
        sources = self.call('GET',f"/transactions/{flow['id']}/sources")['sources']
        self.assertEqual(len(sources),2)
        cells = sorted(sources[0]['mapped_fields'] + sources[0]['unmatched_info'],key=lambda cell:cell['column'])
        self.assertEqual([cell['value'] for cell in cells],original)
        self.assertEqual([cell['header'] for cell in sources[0]['unmatched_info']],['账户','附加','附加','',''])
        self.assertEqual(sources[1]['unmatched_info'][-1]['value'],'另一个值\n第二行')

        again = self.preview('renamed.csv',content)
        self.assertEqual(again['mapping'].get('source_account'),None)
        repeated = self.call('POST','/import/commit',{'preview_id':again['preview_id']})
        self.assertEqual((repeated['new'],repeated['duplicate'],repeated['enriched']),(0,2,0))
        exported = self.call('POST','/backup/plain',{'confirmed':True,'format':'csv'})
        entry = next(csv.DictReader(io.StringIO(exported.data.decode('utf-8-sig'))))
        self.assertEqual(json.loads(entry['未匹配信息'])[0]['字段'][-1]['value'],'多出的列')
        report = self.call('POST','/backup/plain',{'confirmed':True,'format':'xlsx'})
        workbook = load_workbook(io.BytesIO(report.data),read_only=True)
        try:
            self.assertIn('账单来源',workbook.sheetnames)
            self.assertTrue(any(row[7]=='多出的列' for row in workbook['账单来源'].values))
        finally:
            workbook.close()

    def test_builtin_mapping_and_enrichment_of_pending_duplicate(self):
        original = ('支付宝账单\n交易时间,交易分类,交易对方,收支方向,金额,交易单号\n'
                    '2025-01-12 10:30:00,餐饮美食,测试商户,支出,35,ali-1\n').encode()
        meta = self.preview('alipay.csv', original)
        self.call('POST', '/import/commit', {'preview_id': meta['preview_id']})
        receipt = self.overview()['transactions'][0]['id']
        sample = ('交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注,附加字段\n'
                  '2025/01/12 10:30,商户消费,测试商户,耳机保护套,支出,¥35,平台余额,支付成功,tx-1,,备注文案,附加内容').encode('utf-8-sig')
        mapped = self.preview('微信支付账单.csv',sample,{'custom':True})
        self.assertTrue(mapped['needs_mapping'])
        self.assertEqual(mapped['mapping']['description'],3)
        self.assertEqual(mapped['mapping']['payment_method'],6)
        mapping = {key:value for key,value in mapped['mapping'].items() if value is not None}
        meta = self.preview('微信支付账单.csv',sample,{'mapping':mapping})
        self.assertEqual(meta['platform'],'wechat')
        self.assertEqual(meta['counts']['pending'],1)
        self.call('POST','/import/commit',{'preview_id':meta['preview_id']})
        second = self.preview('微信支付账单.csv',sample.replace('附加内容'.encode(),'更多附加'.encode()))
        report = self.call('POST','/import/commit',{'preview_id':second['preview_id']})
        self.assertEqual((report['duplicate'],report['enriched']),(1,1))
        pending = self.call('GET','/import/history')['pending'][0]
        self.call('POST',f"/import/pending/{pending['id']}",{'decision':'same','transaction_id':receipt})
        sources = self.call('GET',f'/transactions/{receipt}/sources')['sources']
        wechat_sources = [source for source in sources if source['platform'] == 'wechat']
        self.assertEqual([source['unmatched_info'][0]['value'] for source in wechat_sources],['附加内容','更多附加'])
        labels = {field for cell in wechat_sources[0]['mapped_fields'] for field in cell['fields']}
        self.assertTrue({'transaction_type','description','payment_method','state'}.issubset(labels))

    def test_reimport_enriches_an_older_transaction_without_changing_its_ledger_fields(self):
        source = ('交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注,附加字段\n'
                  '2025/01/12 10:30,商户消费,测试商户,午餐,支出,¥35,平台余额,支付成功,tx-old,,原备注,附加内容').encode('utf-8-sig')
        preview = self.preview('微信支付账单.csv',source)
        self.call('POST','/import/commit',{'preview_id':preview['preview_id']})
        original = self.overview()['transactions'][0]
        self.call('POST','/transactions/batch',{'ids':[original['id']],'division':'提升'})
        # A ledger row from the previous schema has its transaction data and no source details.
        with self.app.extensions['vault'].write() as db:
            db.execute('DELETE FROM transaction_sources WHERE transaction_id=?',(original['id'],))
        self.assertFalse(self.call('GET',f"/transactions/{original['id']}/sources")['sources'])
        preview = self.preview('微信支付账单.csv',source)
        result = self.call('POST','/import/commit',{'preview_id':preview['preview_id']})
        self.assertEqual((result['new'],result['duplicate'],result['enriched']),(0,1,1))
        updated = self.overview()['transactions'][0]
        self.assertEqual((updated['id'],updated['division'],updated['amount']),(original['id'],'提升',3500))
        details = self.call('GET',f"/transactions/{updated['id']}/sources")['sources']
        self.assertEqual(details[0]['unmatched_info'][0]['value'],'附加内容')

    def test_auth_exports_and_idle(self):
        self.assertEqual(self.client.get('/api/bootstrap').status_code,401)
        legacy_headers = {'X-NoteMoney-Session': self.headers['X-Remi-Session']}
        self.assertEqual(self.client.get('/api/bootstrap', headers=legacy_headers).status_code, 200)
        self.add_transaction(merchant='=2+2')
        self.call('POST','/backup/plain',{'format':'csv'},status=400)
        plain = self.call('POST','/backup/plain',{'format':'csv','confirmed':True})
        self.assertIn('Remi-transactions.csv', plain.headers['Content-Disposition'])
        self.assertIn("'=2+2", plain.data.decode('utf-8-sig'))
        backup = self.call('POST','/backup/encrypted',{'password':'separate-secret'})
        self.assertIn('Remi-backup.nmb', backup.headers['Content-Disposition'])
        exported = backup.data
        salt = exported[len(EXPORT_MAGIC):len(EXPORT_MAGIC)+16]
        payload = unseal(exported,derive('separate-secret',salt),EXPORT_MAGIC)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            tables = json.loads(archive.read('ledger.json'))['tables']
            self.assertEqual(len(tables['transactions']),1)
            self.assertIn('operations.csv',archive.namelist())
        self.call('POST','/logout',status=204)
        self.call('GET','/bootstrap',status=401)
        self.call('POST','/login',{'username':'测试','password':'wrong'},status=401)
        self.call('POST','/login',{'username':'测试','password':self.password},status=429)
        app = create_app(idle_seconds=0.1)
        self.addCleanup(app.extensions['vault'].close)
        client = app.test_client()
        token = client.post('/api/setup',json={'username':'测试','password':self.password}).get_json()['token']
        time.sleep(0.16)
        self.assertIsNone(app.extensions['vault'].key)
        self.assertEqual(client.get('/api/bootstrap',headers={'X-Remi-Session':token}).status_code,401)

    def test_encrypted_persistence_and_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            app = create_app(path)
            client = app.test_client()
            login = {'username':'测试','password':self.password}
            headers = {'X-Remi-Session':client.post('/api/setup', json=login).get_json()['token']}
            self.assertEqual(client.post('/api/transactions',headers=headers,json={
                'direction':'expense','amount':'1','occurred_at':'2025-01-01','merchant':'persisted-secret-marker'}).status_code,201)
            self.assertNotIn(b'SQLite format 3',(path/'ledger.nm').read_bytes())
            self.assertNotIn(b'persisted-secret-marker',(path/'ledger.nm').read_bytes())
            app.extensions['vault'].close()
            app = create_app(path)
            client = app.test_client()
            headers = {'X-Remi-Session':client.post('/api/login',json=login).get_json()['token']}
            self.assertEqual(client.get('/api/overview?anchor=2025-01-01',headers=headers).get_json()['expense'],100)
            restored = client.post('/api/backup/restore',headers=headers,json={'date':today().isoformat(),
                                   'confirmed':True,'password':self.password})
            self.assertEqual(restored.status_code,200,restored.get_json())
            self.assertTrue((path/'before-restore.nm').exists())
            headers = {'X-Remi-Session':client.post('/api/login',json=login).get_json()['token']}
            self.assertEqual(client.get('/api/overview?anchor=2025-01-01',headers=headers).get_json()['expense'],0)
            app.extensions['vault'].close()

    def test_catalog_icons_and_configurable_divisions(self):
        bootstrap = self.call('GET','/bootstrap')
        icon_ids = {item['id'] for item in bootstrap['icons']}
        self.assertTrue(all(row['icon'] in icon_ids for row in bootstrap['categories']))
        seeded = {row['name']:row['icon'] for row in bootstrap['categories']}
        self.assertEqual((seeded['餐饮'],seeded['外卖'],seeded['工资']),('food','takeout','wallet'))
        division = self.call('POST','/catalog/divisions',{'name':'工作开销','sort_order':5,'color':'#265AB4'})['id']
        parent = {'name':'咖啡零食','direction':'expense','default_division':division}
        category = self.call('POST','/catalog/categories',parent)['id']
        child = self.call('POST','/catalog/categories',{**parent,'parent_id':category,'name':'下午加餐'})['id']
        def icons():
            return {row['id']:row['icon'] for row in self.call('GET','/bootstrap')['categories']}
        self.assertEqual((icons()[category],icons()[child]),('coffee','coffee'))
        self.call('PUT',f'/catalog/categories/{child}',{**parent,'parent_id':category,'name':'下午加餐','icon':'groceries'})
        self.assertEqual(icons()[child],'groceries')
        self.call('POST','/catalog/categories',{**parent,'name':'无效图标','icon':'missing'},status=400)
        self.call('POST','/catalog/divisions',{'name':'错误颜色','color':'red'},status=400)
        self.call('POST','/catalog/rules',{'pattern':'办公咖啡','mode':'contains','category_id':child,'division':division})
        self.call('POST','/catalog/budgets',{'name':'工作预算','amount':'100','period':'month','start_date':'2025-01-01','divisions':[division]})
        self.add_transaction(merchant='办公咖啡',amount='35')
        self.call('PUT',f'/catalog/divisions/{division}',{'name':'工作与学习','color':'#2847DD'})
        self.call('PUT','/catalog/divisions/基本',{'name':'日常必需'})
        config = self.call('GET','/bootstrap')
        self.assertEqual(config['division_catalog'][0]['id'],division)
        self.assertEqual(config['division_catalog'][0]['name'],'工作与学习')
        self.assertNotIn('icon',config['division_catalog'][0])
        self.assertEqual(config['division_catalog'][0]['color'],'#2847dd')
        self.assertEqual(next(item['name'] for item in config['division_catalog'] if item['id']=='基本'),'日常必需')
        filtered = self.overview(division=division)
        self.assertEqual((filtered['transactions'][0]['category_id'],filtered['budgets'][0]['used']),(child,3500))
        self.assertEqual(filtered['series'][-1]['divisions'],{division:3500})
        self.assertIn('工作与学习',self.call('POST','/backup/plain',{'format':'csv','confirmed':True}).data.decode('utf-8-sig'))

    def test_category_defaults_never_overwrite_recorded_divisions(self):
        free = self.call('POST','/catalog/categories',{'name':'待定用途','direction':'expense'})['id']
        free_tx = self.add_transaction(category_id=free)
        self.assertEqual(self.overview(division=UNASSIGNED_DIVISION)['transactions'][0]['id'],free_tx)
        category = self.call('POST','/catalog/categories',{'name':'便利店','direction':'expense','default_division':'基本'})['id']
        first = self.add_transaction(category_id=category)
        second = self.add_transaction(category_id=category,division='溢价')
        self.assertEqual(self.overview(division='基本')['transactions'][0]['id'],first)
        self.call('POST','/transactions/batch',{'ids':[first,second],'division':'提升'})
        self.call('POST','/transactions/batch',{'ids':[first],'category_id':free})
        self.call('PUT',f'/transactions/{second}',{'direction':'expense','amount':'35','occurred_at':'2025-01-12','category_id':free})
        reported = self.overview(division='提升')['transactions']
        self.assertEqual({item['id'] for item in reported},{first,second})
        self.assertTrue(all(item['category_id']==free for item in reported))
        self.assertEqual(self.call('GET','/defaults',query_string={'category_id':free})['division'],None)
        self.assertEqual(self.call('GET','/defaults',query_string={'category_id':category})['division'],'基本')
        self.call('PUT',f'/catalog/categories/{category}',{'name':'便利店','direction':'expense','default_division':None})
        self.assertIsNone(self.call('GET','/defaults',query_string={'category_id':category})['division'])
        self.call('POST','/transactions/batch',{'ids':[first],'division':None})
        unassigned = self.overview(division=UNASSIGNED_DIVISION)
        self.assertEqual({item['id'] for item in unassigned['transactions']},{free_tx,first})
        self.assertEqual(unassigned['division_totals'],{UNASSIGNED_DIVISION:7000})
        income = self.add_transaction(direction='income')
        self.call('POST','/transactions/batch',{'ids':[second,income],'division':'溢价'},status=400)
        self.assertEqual(self.overview(division='提升')['transactions'][0]['id'],second)

    def test_legacy_encrypted_ledger_and_snapshot_receive_icons(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            db = connect()
            schema = Path(__file__).parents[1] / 'remi' / 'schema.sql'
            db.executescript(schema.read_text(encoding='utf-8'))
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],1)
            db.execute("INSERT INTO owner VALUES(1,'旧账本')")
            db.execute("INSERT INTO ledger VALUES(1,1,'legacy-device')")
            db.execute("INSERT INTO accounts(id,name,type,opening) VALUES('account-0','现金','现金',0)")
            db.execute("INSERT INTO categories(id,name,direction,division) VALUES('old-cat','宠物用品','expense','提升')")
            db.execute("INSERT INTO rules(id,pattern,mode,priority,category_id,division) VALUES('old-rule','小猫','contains',0,'old-cat','提升')")
            db.execute('''INSERT INTO budgets(id,name,period,amount,start_date,category_ids,divisions,account_ids,carry,enabled)
                          VALUES('old-budget','宠物预算','month',10000,'2025-01-01','[]','["提升"]','[]',0,1)''')
            occurred, offset = parse_time('2025-01-01')
            db.execute('''INSERT INTO transactions(id,direction,amount,occurred_at,timezone_offset,account_id,category_id,division,status)
                          VALUES('old-tx','expense',500,?,?,'account-0','old-cat','提升','actual')''',(occurred,offset))
            salt = secrets.token_bytes(16)
            key = derive(self.password,salt)
            legacy = seal(db.serialize(),key,salt)
            migrate_catalog_icons(db)
            db.execute("INSERT INTO divisions(id,name,icon,color,sort_order) VALUES('legacy-custom','宠物支出','pet','#123456',5)")
            db.execute("UPDATE categories SET division='legacy-custom' WHERE id='old-cat'")
            db.execute("UPDATE transactions SET division='legacy-custom' WHERE id='old-tx'")
            old_catalog = seal(db.serialize(),key,salt)
            db.close()
            (path/'ledger.nm').write_bytes(legacy)
            (path/'snapshots').mkdir()
            (path/'snapshots'/'2025-01-01.nm').write_bytes(legacy)
            (path/'snapshots'/'2025-01-02.nm').write_bytes(old_catalog)
            app = create_app(path)
            self.addCleanup(app.extensions['vault'].close)
            client = app.test_client()
            login = {'username':'旧账本','password':self.password}
            def login_headers():
                response = client.post('/api/login',json=login)
                self.assertEqual(response.status_code,200,response.get_json())
                return {'X-Remi-Session':response.get_json()['token']}
            headers = login_headers()
            self.assertNotEqual((path/'ledger.nm').read_bytes(),legacy)
            config = client.get('/api/bootstrap',headers=headers).get_json()
            self.assertEqual(config['categories'][0]['icon'],'pet')
            self.assertEqual(config['categories'][0]['default_division'],'提升')
            self.assertTrue(all('icon' not in row for row in config['division_catalog']))
            self.assertEqual(config['budgets'][0]['divisions'],['提升'])
            self.assertEqual(config['rules'][0]['division'],'提升')
            reported = client.get('/api/overview',headers=headers,query_string={'anchor':'2025-01-01','division':'提升'}).get_json()
            self.assertEqual((reported['transactions'][0]['id'],reported['budgets'][0]['used']),('old-tx',500))
            self.assertEqual(client.post('/api/backup/restore',headers=headers,json={
                'date':'2025-01-01','confirmed':True,'password':self.password}).status_code,200)
            headers = login_headers()
            restored = client.get('/api/bootstrap',headers=headers).get_json()
            self.assertEqual(restored['categories'][0]['icon'],'pet')
            self.assertEqual(app.extensions['vault'].db.execute('PRAGMA user_version').fetchone()[0],SCHEMA_VERSION)
            self.assertEqual(client.post('/api/backup/restore',headers=headers,json={
                'date':'2025-01-02','confirmed':True,'password':self.password}).status_code,200)
            headers = login_headers()
            restored = client.get('/api/bootstrap',headers=headers).get_json()
            custom = restored['division_catalog'][0]
            self.assertEqual((custom['id'],custom['name'],custom['color']),('legacy-custom','宠物支出','#123456'))
            self.assertNotIn('icon',custom)
            self.assertEqual(restored['categories'][0]['default_division'],'legacy-custom')
            result = client.get('/api/overview',headers=headers,query_string={'anchor':'2025-01-01','division':'legacy-custom'}).get_json()
            self.assertEqual(result['transactions'][0]['id'],'old-tx')
            app.extensions['vault'].close()
