import csv
import functools
import io
import json
import secrets
import sqlite3
import zipfile
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from flask import Flask, Request, Response, jsonify, request, send_file, send_from_directory
from openpyxl import Workbook
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from . import analysis, importing, ledger
from .domain import (ACCOUNT_TYPES, Invalid, SCHEMA_VERSION, TABLES, cents, clean, json_text, local_time, midnight, new_id,
                     parse_day, parse_time, required, today)
from .icons import icon_catalog
from .vault import Backoff, Credentials, EXPORT_MAGIC, Locked, Vault, derive, seal


class MemoryUploadRequest(Request):
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        return io.BytesIO()


def object_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Invalid('请提供有效的表单数据')
    return data


def session_token():
    return request.headers.get('X-Remi-Session') or request.headers.get('X-NoteMoney-Session')


def password(data, new=False):
    value = data.get('password')
    if not isinstance(value, str) or not value or len(value) > 128:
        raise Invalid('请输入口令，最多 128 个字符')
    if new and len(value) < 8:
        raise Invalid('请使用至少 8 个字符的口令')
    return value


def export_records(db):
    return {table: ledger.rows(db, f'SELECT * FROM {table}') for table in ('owner','ledger','operations',*TABLES)}


def plain_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def csv_bytes(records, columns=None):
    text = io.StringIO(newline='')
    writer = csv.writer(text)
    columns = columns or (list(records[0]) if records else [])
    if columns:
        writer.writerow(columns)
        writer.writerows([plain_cell(row.get(column)) for column in columns] for row in records)
    return text.getvalue().encode('utf-8-sig')


def download(binary, name, mime):
    return send_file(io.BytesIO(binary), mimetype=mime, as_attachment=True, download_name=name)


FLUTTER_WEB = Path(__file__).resolve().parents[1] / 'flutter_app' / 'build' / 'web'


def create_app(directory=None, idle_seconds=1800, hosts=None):
    app = Flask(__name__, static_folder='static', static_url_path='/static')
    app.request_class = MemoryUploadRequest
    app.config.update(MAX_CONTENT_LENGTH=10 * 1024 * 1024, MAX_FORM_PARTS=8,
                      TRUSTED_HOSTS=hosts or ['localhost','127.0.0.1','[::1]'])
    vault = Vault(directory, idle_seconds)
    app.extensions['vault'] = vault
    previews = vault.import_previews

    @app.before_request
    def protect_browser_requests():
        if request.path.startswith('/api/') and request.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            return jsonify(error='请从知余页面访问'), 403
        if request.method == 'POST' and request.headers.get('Origin') not in (None, request.host_url.rstrip('/')):
            return jsonify(error='请求来源与当前账本地址不同'), 403

    @app.after_request
    def browser_headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        flutter = request.endpoint in ('flutter_asset', 'index') and flutter_ready()
        script = "'self' 'wasm-unsafe-eval'" if flutter else "'self'"
        base = "'self'" if flutter else "'none'"
        response.headers['Content-Security-Policy'] = (
            f"default-src 'self'; script-src {script}; style-src 'self' 'unsafe-inline'; "
            f"img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri {base}"
        )
        return response

    @app.errorhandler(Invalid)
    def invalid(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(Credentials)
    def bad_credentials(_error):
        return jsonify(error='账号或口令错误'), 401

    @app.errorhandler(Locked)
    def locked(_error):
        return jsonify(error='账本已锁定，请重新解锁'), 401

    @app.errorhandler(Backoff)
    def backed_off(error):
        return jsonify(error=f'请在 {error.args[0]} 秒后重试'), 429, {'Retry-After': str(error.args[0])}

    @app.errorhandler(sqlite3.IntegrityError)
    def integrity(_error):
        return jsonify(error='记录与已有数据冲突，请检查名称或关联'), 409

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error):
        return jsonify(error='上传文件不能超过 10 MB'), 413

    @app.errorhandler(BadRequest)
    def bad_request(_error):
        return jsonify(error='无法读取请求'), 400

    def protected(write=False):
        def decorate(handler):
            @functools.wraps(handler)
            def wrapped(*args, **kwargs):
                with vault.lock:
                    vault.authenticated(session_token())
                    if write:
                        with vault.write() as db:
                            return handler(db, *args, **kwargs)
                    return handler(vault.db, *args, **kwargs)
            return wrapped
        return decorate

    def flutter_ready():
        return all((FLUTTER_WEB / name).is_file() for name in ('index.html', 'flutter_bootstrap.js', '.remi-ready'))

    @app.get('/')
    def index():
        if flutter_ready():
            return send_from_directory(FLUTTER_WEB, 'index.html')
        return app.send_static_file('index.html')

    @app.get('/ui/<path:filename>')
    def flutter_asset(filename):
        if not flutter_ready() or any(part.startswith('.') for part in filename.split('/')):
            return Response(status=404)
        return send_from_directory(FLUTTER_WEB, filename)

    @app.get('/api/status')
    def status():
        return jsonify(configured=vault.configured, idle_seconds=idle_seconds)

    @app.post('/api/setup')
    def setup():
        data = object_body()
        token = vault.setup(required(data.get('username'), '账号', 64), password(data, new=True))
        return jsonify(token=token)

    @app.post('/api/login')
    def login():
        data = object_body()
        with vault.lock:
            token = vault.login(required(data.get('username'), '账号', 64), password(data))
            previews.clear()
        return jsonify(token=token)

    @app.post('/api/logout')
    def logout():
        token = session_token() or request.get_data(as_text=True)
        with vault.lock:
            try:
                vault.authenticated(token, touch=False)
            except Locked:
                return Response(status=204)
            previews.clear()
            vault.close()
        return Response(status=204)

    @app.get('/api/bootstrap')
    @protected(write=True)
    def bootstrap(db):
        ledger.roll_recurrences(db)
        balances = analysis.balances_at(db, midnight(today() + timedelta(days=1)))
        accounts = [{**row, 'balance': balances[row['id']]}
                    for row in ledger.rows(db, 'SELECT * FROM accounts ORDER BY created_seq')]
        rules = ledger.rule_catalog(db)
        budgets = ledger.rows(db, 'SELECT * FROM budgets ORDER BY created_seq')
        for budget in budgets:
            for field in ('category_ids','account_ids','divisions'):
                budget[field] = json.loads(budget[field])
        owner = db.execute('SELECT username FROM owner WHERE id=1').fetchone()[0]
        divisions = ledger.rows(db, 'SELECT * FROM divisions ORDER BY sort_order, created_seq')
        return jsonify(accounts=accounts, categories=analysis.categories(db), account_types=ACCOUNT_TYPES, schema_version=SCHEMA_VERSION,
                       divisions=[item['id'] for item in divisions], division_catalog=divisions, icons=icon_catalog(),
                       rules=rules, budgets=budgets, today=today().isoformat(), owner=owner,
                       snapshots=vault.snapshots(), settings=ledger.get(db,'settings','local'),
                       last_run=ledger.one(db, 'SELECT id FROM rule_runs WHERE undone=0 ORDER BY created_seq DESC LIMIT 1'),
                       pending=db.execute('SELECT count(*) FROM import_pending WHERE resolution IS NULL').fetchone()[0])

    @app.get('/api/overview')
    @protected()
    def overview(db):
        return jsonify(analysis.overview(db, request.args))

    @app.get('/api/defaults')
    @protected()
    def defaults(db):
        return jsonify(ledger.defaults(db, request.args.get('direction','expense'), request.args.get('merchant',''),
                                       request.args.get('category_id'), account_id=request.args.get('account_id')))

    @app.get('/api/receipts')
    @protected()
    def receipts(db):
        return jsonify(ledger.rows(db, '''SELECT id,merchant,note,amount,occurred_at FROM transactions
                       WHERE direction='income' AND status='actual' AND adjustment=0 AND deleted=0 AND merged_into IS NULL
                       AND (reimbursement_for IS NULL OR reimbursement_for=?) ORDER BY occurred_at DESC LIMIT 200''',
                       (request.args.get('expense'),)))

    @app.post('/api/transactions')
    @protected(write=True)
    def create_transaction(db):
        record_id = ledger.transaction(db, object_body())
        ledger.roll_recurrences(db)
        return jsonify(id=record_id), 201

    @app.post('/api/transactions/batch')
    @protected(write=True)
    def batch(db):
        return jsonify(updated=ledger.batch_edit(db, object_body()))

    @app.post('/api/transactions/merge')
    @protected(write=True)
    def merge(db):
        data = object_body()
        ledger.merge(db, data.get('main_id'), data.get('other_id'))
        return jsonify(ok=True)

    @app.route('/api/transactions/<record_id>', methods=('PUT','DELETE'))
    @protected(write=True)
    def update_transaction(db, record_id):
        if request.method == 'DELETE':
            ledger.delete_transaction(db, record_id)
        else:
            ledger.transaction(db, object_body(), record_id)
            ledger.roll_recurrences(db)
        return jsonify(id=record_id)

    @app.post('/api/transactions/<record_id>/<action>')
    @protected(write=True)
    def transaction_action(db, record_id, action):
        data = object_body()
        if action == 'refund':
            timestamp, _ = parse_time(data.get('occurred_at'))
            ledger.refund(db, record_id, cents(data.get('amount')), timestamp, clean(data.get('note'), 1500))
        elif action == 'reimbursement':
            ledger.link_reimbursement(db, record_id, data.get('income_id'))
        elif action == 'unlink-reimbursement':
            receipt = ledger.need(db, 'transactions', data.get('income_id'), '报销回款')
            if receipt['reimbursement_for'] != record_id:
                raise Invalid('报销关联不存在')
            ledger.save(db, 'transactions', receipt['id'], {'reimbursement_for': None})
            ledger.refresh_reimbursement(db, record_id)
        elif action == 'confirm':
            ledger.confirm_virtual(db, record_id)
        elif action == 'recurrence':
            ledger.pause_recurrence(db, record_id, bool(data.get('paused')))
        elif action == 'dispose':
            ledger.finish_amortization(db, record_id, data.get('date'))
        else:
            return jsonify(error='操作不存在'), 404
        return jsonify(ok=True)

    @app.get('/api/transactions/<record_id>/sources')
    @protected()
    def transaction_sources(db, record_id):
        return jsonify(sources=importing.transaction_sources(db, record_id), fields=importing.FIELD_LABELS)

    @app.delete('/api/refunds/<record_id>')
    @protected(write=True)
    def delete_refund(db, record_id):
        ledger.need(db, 'refunds', record_id, '退款')
        ledger.save(db, 'refunds', record_id, {'deleted': 1})
        return jsonify(ok=True)

    @app.post('/api/accounts/<record_id>/reconcile')
    @protected(write=True)
    def reconcile(db, record_id):
        return jsonify(adjustment=analysis.reconcile(db, record_id, object_body()))

    @app.route('/api/catalog/<kind>', methods=('POST',), defaults={'record_id': None})
    @app.route('/api/catalog/<kind>/<record_id>', methods=('PUT',))
    @protected(write=True)
    def catalog(db, kind, record_id):
        handler = {'accounts': ledger.account, 'categories': ledger.category, 'divisions': ledger.division,
                   'rules': ledger.rule, 'budgets': analysis.budget}.get(kind)
        if handler is None:
            return jsonify(error='项目不存在'), 404
        saved = handler(db, object_body(), record_id)
        if kind == 'rules':
            return jsonify(id=saved, rules=ledger.rule_catalog(db))
        return jsonify(id=saved)

    @app.get('/api/catalog/rules')
    @protected()
    def rule_catalog(db):
        return jsonify(rules=ledger.rule_catalog(db))

    @app.delete('/api/catalog/rules/<record_id>')
    @protected(write=True)
    def delete_rule(db, record_id):
        ledger.need(db, 'rules', record_id, '匹配规则')
        ledger.save(db, 'rules', record_id, {'deleted': 1})
        return jsonify(rules=ledger.rule_catalog(db))

    @app.post('/api/rules/replay')
    @protected(write=True)
    def replay(db):
        changes = ledger.replay_rules(db)
        run_id = ledger.save(db, 'rule_runs', new_id(), {'changes': json_text(changes)}) if changes else None
        return jsonify(id=run_id, updated=len({record_id for _, record_id, _, _ in changes}))

    @app.post('/api/rules/<record_id>/undo')
    @protected(write=True)
    def undo(db, record_id):
        run = ledger.need(db,'rule_runs',record_id,'规则回放')
        if run['undone']:
            raise Invalid('此回放已经撤销')
        ledger.undo_rules(db, json.loads(run['changes']))
        ledger.save(db, 'rule_runs', record_id, {'undone': 1})
        return jsonify(ok=True)

    @app.post('/api/import/preview')
    @protected()
    def preview(db):
        upload = request.files.get('file')
        if not upload or not upload.filename:
            raise Invalid('请选择账单文件')
        try:
            settings = json.loads(request.form.get('settings', '{}'))
        except json.JSONDecodeError as exc:
            raise Invalid('无法读取导入设置') from exc
        if not isinstance(settings, dict):
            raise Invalid('导入设置无效')
        meta, items = importing.preview(db, upload.filename, upload.read(), settings)
        if not meta.get('needs_mapping'):
            token = secrets.token_urlsafe(18)
            previews.clear()
            previews[token] = (vault.token, vault.version, meta, items)
            meta['preview_id'] = token
        return jsonify(meta)

    def require_preview(token):
        cached = previews.get(token)
        if not cached or cached[0] != vault.token or cached[1] != vault.version:
            raise Invalid('账本已变化，请重新预览账单')
        return cached[2], cached[3]

    @app.get('/api/import/preview/<token>')
    @protected()
    def preview_rows(_db, token):
        _, items = require_preview(token)
        return jsonify(importing.preview_page(items, request.args.get('page', 1)))

    @app.post('/api/import/preview/<token>/classification')
    @protected()
    def preview_classification(db, token):
        _, items = require_preview(token)
        data = object_body()
        page = importing.preview_page(items, data.get('page', 1))
        importing.edit_preview_classification(db, items, data)
        return jsonify(importing.preview_page(items, page['page']))

    @app.post('/api/import/preview/<token>/mapping')
    @protected()
    def preview_mapping(db, token):
        meta, items = require_preview(token)
        data = object_body()
        page = importing.preview_page(items, data.get('page', 1))['page']
        with vault.write():
            changes, matched = importing.save_preview_mapping(db, meta['account_id'], items, data)
        for record in matched:
            record.update(changes)
        previews[token] = (vault.token, vault.version, meta, items)
        return jsonify(preview=importing.preview_page(items, page), rules=ledger.rule_catalog(db), updated=len(matched))

    @app.put('/api/import/mappings/<account_id>')
    @protected(write=True)
    def account_import_mappings(db, account_id):
        rules = importing.save_account_mappings(db, account_id, object_body().get('rules'))
        return jsonify(rules=rules)

    @app.post('/api/import/commit')
    @protected()
    def commit(db):
        token = clean(object_body().get('preview_id'))
        meta, items = require_preview(token)
        with vault.write():
            report = importing.commit(db, meta, items)
        previews.pop(token, None)
        return jsonify(report)

    @app.get('/api/import/history')
    @protected()
    def history(db):
        reports = [{**item, 'report': json.loads(item['report'])} for item in ledger.rows(db, 'SELECT * FROM import_batches ORDER BY created_seq DESC LIMIT 100')]
        pending = [{**item, 'payload': json.loads(item['payload']),
                    'candidates': list(importing.review_candidates(db, json.loads(item['candidates'])))}
                   for item in ledger.rows(db, 'SELECT * FROM import_pending WHERE resolution IS NULL ORDER BY created_seq')]
        stats = {}
        for item in ledger.rows(db, 'SELECT batch_id,resolution,count(*) AS n FROM import_pending GROUP BY batch_id,resolution'):
            stats.setdefault(item['batch_id'], {})[item['resolution'] or 'open'] = item['n']
        for report in reports:
            report['review'] = stats.get(report['id'], {})
        return jsonify(reports=reports, pending=pending, can_keep_imported=True)

    @app.post('/api/import/pending/<record_id>')
    @protected(write=True)
    def pending(db, record_id):
        return jsonify(id=importing.resolve(db, record_id, object_body()))

    @app.put('/api/settings')
    @protected(write=True)
    def settings(db):
        ledger.save(db, 'settings', 'local', {'amortization_hint': cents(object_body().get('amortization_hint'), zero=True)})
        return jsonify(ok=True)

    @app.get('/api/operations')
    @protected()
    def operations(db):
        return jsonify(ledger.rows(db, 'SELECT * FROM operations WHERE target_id=? ORDER BY seq DESC LIMIT 100', (request.args.get('id'),)))

    @app.post('/api/backup/encrypted')
    @protected()
    def encrypted(db):
        secret = password(object_body(), new=True)
        tables = export_records(db)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as file:
            file.writestr('ledger.json', json_text({'schema_version': db.execute('PRAGMA user_version').fetchone()[0], 'tables': tables}))
            for table, records in tables.items():
                columns = [row[1] for row in db.execute(f'PRAGMA table_info({table})')]
                file.writestr(f'{table}.csv', csv_bytes(records, columns))
        salt = secrets.token_bytes(16)
        return download(seal(archive.getvalue(), derive(secret, salt), salt, EXPORT_MAGIC), 'Remi-backup.nmb', 'application/octet-stream')

    @app.post('/api/backup/plain')
    @protected()
    def plain(db):
        data = object_body()
        if data.get('confirmed') is not True:
            raise Invalid('导出的明文文件不再受保护，请确认后继续')
        catalog = {row['id']: row['label'] for row in analysis.categories(db)}
        accounts = {row['id']: row['name'] for row in ledger.rows(db, 'SELECT id,name FROM accounts')}
        divisions = {row['id']: row['name'] for row in ledger.rows(db, 'SELECT id,name FROM divisions')}
        columns = ('交易时间','收支','金额（元）','账户','分类','划分','商户','备注','状态','来源','退款（元）','交易ID')
        entries = [dict(zip(columns, (local_time(row['occurred_at']).isoformat(sep=' '),
                   {'expense':'支出','income':'收入','transfer':'转账'}[row['direction']], row['amount'] / 100,
                   accounts.get(row['account_id'], ''), catalog.get(row['category_id'], ''), divisions.get(row['division'], ''), row['merchant'],
                   row['note'], {'actual':'真实','virtual':'虚拟','excluded':'排除'}[row['status']], row['platform'], row['refund_total'] / 100, row['id'])))
                   for row in analysis.dataset(db) if row['transfer_side'] != 1]
        source_rows = ledger.rows(db, '''WITH RECURSIVE linked(id, transaction_root) AS (
                   SELECT id,id FROM transactions WHERE deleted=0 AND merged_into IS NULL
                   UNION ALL SELECT t.id,l.transaction_root FROM transactions t JOIN linked l ON l.id=t.merged_into
                   ) SELECT l.transaction_root,s.* FROM transaction_sources s JOIN linked l ON l.id=s.transaction_id
                   ORDER BY s.created_seq''')
        if data.get('format') == 'xlsx':
            document = Workbook(write_only=True)
            sheet = document.create_sheet('交易')
            sheet.append(columns)
            for row in entries:
                sheet.append([plain_cell(row[column]) for column in columns])
            if source_rows:
                detail = document.create_sheet('账单来源')
                detail.append(('交易ID','来源文件','来源行号','列号','原始列名','映射字段','内容分段','原始值'))
                for source in map(importing.decoded_source, source_rows):
                    cells = sorted([*source['mapped_fields'], *source['unmatched_info']], key=lambda cell: cell['column'])
                    for cell in cells:
                        label = ' / '.join(importing.FIELD_LABELS[field] for field in cell.get('fields', [])) or '未匹配信息'
                        value = cell['value']
                        chunks = [value[i:i+16000] for i in range(0, len(value), 16000)] if isinstance(value, str) and value else [value]
                        for index, chunk in enumerate(chunks, 1):
                            detail.append([plain_cell(field) for field in (source['transaction_root'], source['source_file'],
                                           source['source_line'], cell['column'], cell['header'], label, index, chunk)])
            buffer = io.BytesIO()
            document.save(buffer)
            return download(buffer.getvalue(), 'Remi-transactions.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        if source_rows:
            source_columns = {'原始账单字段': 'mapped_fields', '未匹配信息': 'unmatched_info'}
            grouped = defaultdict(list)
            for source in map(importing.decoded_source, source_rows):
                grouped[source['transaction_root']].append(source)
            for entry in entries:
                for name, key in source_columns.items():
                    details = [{'文件': source['source_file'], '行号': source['source_line'], '字段': source[key]}
                               for source in grouped[entry['交易ID']] if source[key]]
                    entry[name] = json_text(details) if details else ''
            columns = (*columns, *source_columns)
        return download(csv_bytes(entries, columns), 'Remi-transactions.csv', 'text/csv; charset=utf-8')

    @app.post('/api/backup/restore')
    @protected()
    def restore(_db):
        data = object_body()
        if data.get('confirmed') is not True:
            raise Invalid('请确认覆盖当前账本')
        vault.restore(parse_day(data.get('date')).isoformat(), password(data))
        previews.clear()
        return jsonify(ok=True)

    return app
