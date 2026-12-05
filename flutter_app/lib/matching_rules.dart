import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'ledger.dart';
import 'ui.dart';

const importRuleFields = {
  'original_category': '原始分类',
  'original_direction': '原始收支类型',
  'original_division': '原始划分',
};
const _directions = {'expense': '支出', 'income': '收入'};
const _importDirections = {..._directions, 'excluded': '不计收支'};
const _merchantModes = {'contains': '包含', 'exact': '等于', 'regex': '正则'};
const _globalAccounts = '__global__';

class MatchingRules extends StatefulWidget {
  const MatchingRules(this.model, {super.key, this.initialAccount = ''});

  final LedgerModel model;
  final String initialAccount;

  @override
  State<MatchingRules> createState() => _MatchingRulesState();
}

class _MatchingRulesState extends State<MatchingRules> {
  late final _filters = <String, dynamic>{'account_id': widget.initialAccount};
  LedgerModel get _model => widget.model;

  void _update(Json response) {
    _model.updateMatchingRules(records(response['rules']));
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    if (!_model.supportsUnifiedRules) {
      return const Note('重启知余服务后可管理合并后的匹配规则。');
    }
    final fields = Fields(context, _filters, setState);
    final account = fields.value('account_id');
    final allRules = records(_model.data?['rules']);
    final visible = allRules.where((rule) {
      if (account.isEmpty) return true;
      return account == _globalAccounts
          ? rule['account_id'] == null
          : rule['account_id'] == account;
    }).toList();
    Future<void> edit([Json? rule]) => _editRule(
      context,
      _model,
      _update,
      rule: rule,
      account: account == _globalAccounts ? '' : account,
    );

    return Panel(
      title: '匹配规则',
      actions: [
        if (_model.data?['last_run'] != null)
          button(
            '撤销上次回放',
            () => confirm(
              context,
              '撤销规则回放',
              '撤销最近一次商户规则回放？',
              () => mutate(
                context,
                _model,
                "/rules/${object(_model.data?['last_run'])['id']}/undo",
                'POST',
                {},
                '已撤销回放',
              ),
            ),
          ),
        if (allRules.any((rule) => !flag(rule['import_only'])))
          button(
            '应用商户规则到历史交易',
            () => confirm(
              context,
              '应用商户规则',
              '按现有商户规则更新历史流水的分类、划分或分摊设置？',
              () async {
                final result = object(
                  await _model.api.call(
                    '/rules/replay',
                    method: 'POST',
                    body: {},
                  ),
                );
                await _model.refresh();
                message(context, '已更新 ${result['updated']} 笔交易');
              },
            ),
          ),
        button('新增规则', () => edit(), icon: Icons.add, primary: true),
      ],
      child: stack([
        Align(
          alignment: Alignment.centerLeft,
          child: SizedBox(
            width: 265,
            child: fields.select('account_id', '规则账户', {
              _globalAccounts: '不区分账户',
              ..._model.options(_model.accounts),
            }, blank: '全部账户'),
          ),
        ),
        if (visible.isEmpty) const EmptyState('没有符合条件的匹配规则。'),
        for (final rule in visible)
          entry(
            _conditions(rule),
            _outcomes(rule),
            actions: [
              button('编辑', () => edit(rule)),
              button(
                '删除',
                () => confirm(context, '删除规则', '删除这条匹配规则？', () async {
                  final result = object(
                    await _model.api.call(
                      '/catalog/rules/${rule['id']}',
                      method: 'DELETE',
                    ),
                  );
                  _update(result);
                }),
              ),
            ],
          ),
      ]),
    );
  }

  String _conditions(Json rule) {
    final fields = object(rule['import_conditions']);
    return [
      if (string(rule['pattern']).isNotEmpty)
        '商户${_merchantModes[rule['mode']] ?? '包含'} ${rule['pattern']}',
      for (final field in importRuleFields.entries)
        if (fields.containsKey(field.key))
          '${field.value} ${fields[field.key]}',
      if (fields.containsKey('match_direction'))
        '匹配方向 ${_directions[fields['match_direction']]}',
    ].join(' · ');
  }

  String _outcomes(Json rule) => [
    rule['account_id'] == null ? '不区分账户' : _model.account(rule['account_id']),
    if (rule['import_direction'] != null)
      _importDirections[rule['import_direction']] ?? '',
    if (rule['category_id'] != null) _model.categoryLabel(rule['category_id']),
    if (rule['division'] != null || flag(rule['clear_division']))
      _model.division(rule['division']),
    if (rule['months'] != null) '${rule['months']} 个月',
    if (number(rule['priority']) > 0) '优先级 ${rule['priority']}',
  ].join(' · ');
}

Future<void> _editRule(
  BuildContext context,
  LedgerModel model,
  ValueChanged<Json> saved, {
  Json? rule,
  required String account,
}) => showLedgerForm(
  context,
  rule == null ? '新增匹配规则' : '编辑匹配规则',
  initial: {
    'account_id': account,
    'mode': 'contains',
    'priority': 0,
    ...?rule,
    ...object(rule?['import_conditions']),
    if (flag(rule?['clear_division'])) 'division': unassigned,
  },
  body: (f) {
    final scope = f.value('match_direction');
    final direction = scope.isEmpty ? f.value('import_direction') : scope;
    void validateCategory(String value) {
      final category = f.value('category_id');
      if (_directions.containsKey(value) &&
          category.isNotEmpty &&
          model.category(category)['direction'] != value) {
        f.set('category_id', '');
      }
    }

    return stack([
      grid([
        f.select(
          'account_id',
          '适用账户',
          model.options(model.accounts),
          blank: '不区分账户',
        ),
        f.text('priority', '优先级', numeric: true),
        f.text('pattern', '商户名称或关键词', max: 250),
        f.select('mode', '商户匹配方式', _merchantModes, required: true),
      ], minimum: 205),
      ExpansionTile(
        title: const Text('账单字段条件'),
        initiallyExpanded:
            object(rule?['import_conditions']).isNotEmpty ||
            rule?['import_direction'] != null,
        maintainState: true,
        children: [
          grid([
            for (final field in importRuleFields.entries)
              f.text(field.key, field.value, max: 250),
            f.select(
              'match_direction',
              '匹配方向',
              _directions,
              blank: '不限方向',
              changed: (value) {
                if (value.isNotEmpty) f.set('import_direction', '');
                validateCategory(value);
              },
            ),
            if (scope.isEmpty)
              f.select(
                'import_direction',
                '导入收支类型',
                _importDirections,
                blank: '保持自动判断',
                changed: validateCategory,
              ),
          ], minimum: 205),
        ],
      ),
      grid(
        [
          f.select(
            'category_id',
            '匹配分类',
            model.categoryOptions(
              direction: _directions.containsKey(direction) ? direction : null,
            ),
            blank: '保持自动匹配',
          ),
          f.select('division', '划分', {
            ...model.options(model.divisions),
            unassigned: '未划分',
          }, blank: '保持自动匹配'),
          f.text('months', '分摊月数（可选）', numeric: true),
        ],
        minimum: 180,
        count: 3,
      ),
    ]);
  },
  submit: (values) async {
    final division = string(values['division']);
    final result = object(
      await model.api.call(
        rule == null ? '/catalog/rules' : '/catalog/rules/${rule['id']}',
        method: rule == null ? 'POST' : 'PUT',
        body: {
          for (final key in [
            'account_id',
            'priority',
            'pattern',
            'mode',
            'category_id',
            'import_direction',
            'months',
          ])
            key: values[key],
          'division': division == unassigned ? null : division,
          'clear_division': division == unassigned,
          'import_conditions': {
            for (final key in [...importRuleFields.keys, 'match_direction'])
              if (string(values[key]).trim().isNotEmpty) key: values[key],
          },
        },
      ),
    );
    saved(result);
  },
);
