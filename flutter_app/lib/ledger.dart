import 'dart:async';

import 'package:flutter/foundation.dart';

import 'browser.dart';

const directions = {'expense': '支出', 'income': '收入', 'transfer': '转账'};
const statuses = {'actual': '真实', 'virtual': '虚拟', 'excluded': '排除'};
const reimbursements = {
  'none': '无需报销',
  'eligible': '可报销',
  'pending': '待报销',
  'reimbursed': '已报销',
};
const periods = {
  'day': '日',
  'week': '周',
  'month': '月',
  'year': '年',
  'custom': '自定义',
};
const modes = {'amortized': '分摊视角', 'cash': '现金流视角'};
const platforms = {
  'wechat': '微信支付',
  'alipay': '支付宝',
  'jd': '京东白条',
  'system': '系统',
};
const budgetPeriods = {'month': '月度', 'year': '年度', 'custom': '自定义'};
const catalogTabs = {
  'accounts': '账户',
  'categories': '分类',
  'divisions': '划分',
  'rules': '匹配规则',
  'backup': '备份与偏好',
};
const unassigned = '__unassigned__';

String yuan(Object? value) => (number(value) / 100).toStringAsFixed(2);

String money(Object? value) {
  final amount = number(value);
  final digits = yuan(amount.abs()).split('.');
  final whole = digits.first.replaceAllMapped(
    RegExp(r'\B(?=(\d{3})+(?!\d))'),
    (_) => ',',
  );
  return '${amount < 0 ? '−' : ''}¥$whole.${digits.last}';
}

String dateIso(DateTime value) => value.toIso8601String().split('T').first;
String nowLocal() => DateTime.now()
    .toUtc()
    .add(const Duration(hours: 8))
    .toIso8601String()
    .substring(0, 19);
String localAt(Object? timestamp) =>
    DateTime.fromMillisecondsSinceEpoch(number(timestamp) * 1000, isUtc: true)
        .add(const Duration(hours: 8))
        .toIso8601String()
        .substring(0, 19)
        .replaceFirst('T', ' ');

String shiftDate(String anchor, String view, int step) {
  final start = DateTime.parse(anchor);
  return dateIso(switch (view) {
    'month' => DateTime(start.year, start.month + step),
    'year' => DateTime(start.year + step),
    _ => DateTime(
      start.year,
      start.month,
      start.day + step * (view == 'week' ? 7 : 1),
    ),
  });
}

String priorYear(String today) {
  final date = DateTime.parse(today);
  final previousMonthEnd = DateTime(date.year - 1, date.month + 1, 0).day;
  return dateIso(
    DateTime(
      date.year - 1,
      date.month,
      date.day.clamp(1, previousMonthEnd).toInt(),
    ),
  );
}

enum LedgerPage { overview, transactions, imports, budgets, catalog }

class LedgerModel extends ChangeNotifier {
  LedgerModel(this.api) {
    api.onActivity = _renewIdle;
    api.onLocked = clear;
  }

  final BrowserApi api;
  bool? configured;
  String authMessage = '';
  String loadError = '';
  int idleSeconds = 1800;
  Timer? _idle;
  int _loadSequence = 0;
  LedgerPage page = LedgerPage.overview;
  LedgerPage? loadedPage;
  String tab = 'accounts';
  String categoryDrill = '';
  bool trendStack = false;
  bool loading = false;
  int pageNumber = 0;
  Json? data;
  Json report = {};
  Json importHistory = {};
  final selected = <String, Json>{};
  final filters = <String, String>{'view': 'month', 'mode': 'amortized'};

  List<Json> get accounts => records(data?['accounts']);
  List<Json> get categories => records(data?['categories']);
  List<Json> get divisions => records(data?['division_catalog']);
  List<Json> get budgets => records(data?['budgets']);
  List<Json> get icons => records(data?['icons']);
  bool get supportsImportPreviewEditing => number(data?['schema_version']) >= 5;
  String get today => string(data?['today']);
  String get view => filters['view']!;
  String get mode => filters['mode']!;
  String get anchor => filters['anchor'] ?? today;
  String get range => array(report['range']).join(' 至 ');
  int get transactionCount => number(report['transaction_count']);
  int get lastPage => transactionCount > 0 ? (transactionCount - 1) ~/ 40 : 0;

  Json _find(List<Json> items, Object? id) =>
      items.firstWhere((item) => item['id'] == id, orElse: () => {});
  Json category(Object? id) => _find(categories, id);
  String account(Object? id) => _find(accounts, id)['name'] ?? '—';
  bool get supportsUnifiedRules => number(data?['schema_version']) >= 6;
  void updateMatchingRules(List<Json> rules) {
    final current = data;
    if (current != null) current['rules'] = rules;
  }

  String? divisionColor(Object? id) => _find(divisions, id)['color'] as String?;
  String division(Object? id) =>
      _find(divisions, id)['name'] ??
      (string(id).isEmpty || id == unassigned ? '未划分' : string(id));
  String glyph(Object? id) => _find(icons, id)['glyph'] ?? '🏷';
  String categoryLabel(Object? id) {
    final item = category(id);
    return item.isEmpty ? '未分类' : '${glyph(item['icon'])} ${item['label']}';
  }

  Map<String, String> options(List<Json> rows, {String label = 'name'}) => {
    for (final row in rows) string(row['id']): string(row[label]),
  };

  Map<String, String> categoryOptions({
    String? direction,
    bool roots = false,
    Object? exclude,
  }) => {
    for (final row in categories)
      if ((direction == null || row['direction'] == direction) &&
          (!roots || row['parent_id'] == null) &&
          row['id'] != exclude)
        string(row['id']): categoryLabel(row['id']),
  };

  Future<void> initialize() async {
    try {
      final status = object(await api.call('/status'));
      configured = flag(status['configured']);
      idleSeconds = number(status['idle_seconds']);
      authMessage = '';
    } catch (error) {
      authMessage = error.toString();
    }
    notifyListeners();
  }

  Future<void> unlock(Json fields) async {
    final result = object(
      await api.call(
        configured == true ? '/login' : '/setup',
        method: 'POST',
        body: fields,
      ),
    );
    api.token = string(result['token']);
    configured = true;
    authMessage = '';
    _renewIdle();
    try {
      await bootstrap();
    } catch (_) {
      await lock();
      rethrow;
    }
    filters['anchor'] = today;
    await load();
  }

  Future<void> bootstrap() async {
    data = object(await api.call('/bootstrap'));
  }

  void _renewIdle() {
    _idle?.cancel();
    _idle = Timer(
      Duration(seconds: idleSeconds),
      () => unawaited(lock('账本因闲置已锁定')),
    );
  }

  Future<void> lock([String message = '']) async {
    final logout = api.token.isEmpty
        ? null
        : api.call('/logout', method: 'POST');
    clear(message);
    try {
      await logout;
    } catch (_) {
      // The local session is already cleared. The service also expires idle sessions.
    }
  }

  void clear([String message = '']) {
    api.clear();
    _idle?.cancel();
    _loadSequence++;
    data = null;
    report = {};
    loadedPage = null;
    importHistory = {};
    selected.clear();
    loadError = '';
    authMessage = message;
    loading = false;
    notifyListeners();
  }

  Future<void> go(LedgerPage next, {String? catalogTab}) async {
    page = next;
    if (next == LedgerPage.overview && view == 'day') filters['view'] = 'week';
    if (catalogTab != null) tab = catalogTab;
    await resetPaging();
  }

  Future<void> applyFilters(Map<String, String> changes) async {
    final previous = Map<String, String>.of(filters);
    filters.addAll(changes);
    await resetPaging();
    if (data == null || loadError.isEmpty) return;
    final error = loadError;
    filters
      ..clear()
      ..addAll(previous);
    await load();
    throw LedgerError(error);
  }

  Future<void> resetPaging() {
    selected.clear();
    pageNumber = 0;
    categoryDrill = '';
    return load();
  }

  Future<void> load() async {
    if (data == null) return;
    final sequence = ++_loadSequence;
    loading = true;
    loadError = '';
    notifyListeners();
    try {
      final currentPage = page;
      if (currentPage == LedgerPage.imports) {
        final result = object(await api.call('/import/history'));
        if (sequence != _loadSequence) return;
        importHistory = result;
      } else if (currentPage != LedgerPage.catalog) {
        final transactions = currentPage == LedgerPage.transactions;
        final result = object(
          await api.call(
            '/overview',
            query: {
              for (final item in filters.entries)
                if (item.value.isNotEmpty) item.key: item.value,
              if (currentPage == LedgerPage.overview) 'charts': 'adaptive',
              'transactions': transactions ? '1' : '0',
              if (transactions) 'limit': '40',
              if (transactions) 'offset': '${pageNumber * 40}',
            },
          ),
        );
        if (sequence != _loadSequence) return;
        report = result;
        if (transactions && pageNumber > lastPage) {
          pageNumber = lastPage;
          await load();
          return;
        }
      }
      loadedPage = currentPage;
    } catch (error) {
      if (sequence == _loadSequence) loadError = error.toString();
    } finally {
      if (sequence == _loadSequence) {
        loading = false;
        notifyListeners();
      }
    }
  }

  Future<void> refresh() async {
    await bootstrap();
    await load();
  }

  void repaint() => notifyListeners();

  @override
  void dispose() {
    _idle?.cancel();
    api.onActivity = null;
    api.onLocked = null;
    api.dispose();
    super.dispose();
  }
}

bool selectable(Json row) =>
    !flag(row['adjustment']) &&
    row['disposal_for'] == null &&
    row['direction'] != 'transfer';

String transactionLabel(Json row) => [
  row['merchant'],
  row['note'],
  directions[row['direction']],
].map(string).firstWhere((s) => s.isNotEmpty, orElse: () => '交易');
