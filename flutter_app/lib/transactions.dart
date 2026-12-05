import 'dart:async';
import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'ledger.dart';
import 'ui.dart';

class TransactionPage extends StatelessWidget {
  const TransactionPage(this.model, {super.key});
  final LedgerModel model;

  @override
  Widget build(BuildContext context) {
    final current = records(model.report['transactions']);
    final candidates = current.where(selectable).toList();
    final checked =
        candidates.isNotEmpty &&
        candidates.every((row) => model.selected.containsKey(row['id']));
    final selection = model.selected.values.toList();
    final newRecord = button(
      '记一笔',
      () => perform(context, () => editTransaction(context, model)),
      icon: Icons.add,
      primary: true,
    );
    return stack([
      PageTitle(
        '交易明细',
        actions: [
          button(
            '管理划分',
            () => model.go(LedgerPage.catalog, catalogTab: 'divisions'),
          ),
          button(
            '计划支出',
            () => perform(
              context,
              () => editTransaction(context, model, virtual: true),
            ),
          ),
          newRecord,
        ],
      ),
      filterBar(context, model),
      SummaryMetrics(model, emphasis: false),
      Panel(
        title: '${model.transactionCount} 笔交易',
        actions: [
          if (selection.isNotEmpty) ...[
            Muted('已选 ${selection.length} 笔'),
            button('批量编辑', () => _batch(context, model, selection)),
            if (selection.every((row) => row['direction'] == 'expense'))
              button(
                '调整划分',
                () => _batch(context, model, selection, divisionOnly: true),
              ),
            if (selection.length == 2)
              button('合并两条', () => _merge(context, model, selection)),
          ],
        ],
        child: current.isEmpty
            ? EmptyState('这个区间还没有交易。', action: newRecord)
            : stack([
                Row(
                  children: [
                    Checkbox(
                      value: checked,
                      onChanged: candidates.isEmpty
                          ? null
                          : (on) {
                              for (final row in candidates) {
                                final id = string(row['id']);
                                if (on == true) {
                                  model.selected[id] = row;
                                } else {
                                  model.selected.remove(id);
                                }
                              }
                              model.repaint();
                            },
                    ),
                    const Text('选择本页'),
                  ],
                ),
                LayoutBuilder(
                  builder: (context, limits) {
                    if (limits.maxWidth < 700) {
                      return stack([
                        for (final row in current) _mobileRow(context, row),
                      ], gap: 2);
                    }
                    return ledgerTable(
                      const [
                        '',
                        '发生时间',
                        '商户 / 备注',
                        '分类',
                        '划分',
                        '账户',
                        '收支类型',
                        '状态',
                        '口径金额',
                        '',
                      ],
                      [for (final row in current) _cells(context, row)],
                      rowTint: (index) => divisionTint(
                        context,
                        model,
                        current[index]['division'],
                      ),
                    );
                  },
                ),
                if (model.lastPage > 0)
                  Wrap(
                    spacing: 10,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Muted(
                        '${model.pageNumber + 1} / ${model.lastPage + 1} 页',
                      ),
                      button(
                        '上一页',
                        model.pageNumber == 0
                            ? null
                            : () {
                                model.pageNumber--;
                                model.load();
                              },
                      ),
                      button(
                        '下一页',
                        model.pageNumber == model.lastPage
                            ? null
                            : () {
                                model.pageNumber++;
                                model.load();
                              },
                      ),
                    ],
                  ),
              ]),
      ),
    ], gap: 16);
  }

  Widget _checkbox(Json row) {
    final id = string(row['id']);
    return selectable(row)
        ? Semantics(
            label: '选择 ${transactionLabel(row)}',
            child: Checkbox(
              value: model.selected.containsKey(id),
              onChanged: (on) {
                if (on == true) {
                  model.selected[id] = row;
                } else {
                  model.selected.remove(id);
                }
                model.repaint();
              },
            ),
          )
        : const SizedBox(width: 22);
  }

  String _category(Json row) => row['category_id'] == null
      ? directions[row['direction']] ?? ''
      : model.categoryLabel(row['category_id']);

  Widget _division(Json row) =>
      row['division'] != null ||
          row['direction'] == 'expense' && !flag(row['adjustment'])
      ? DivisionLabel(model, row['division'])
      : const Text('—');

  String _account(Json row) => row['direction'] == 'transfer'
      ? '${model.account(row['account_id'])} 至 ${model.account(row['destination_id'])}'
      : model.account(row['account_id']);

  String _status(Json row) {
    if (flag(row['adjustment'])) return '余额校准';
    if (row['disposal_for'] != null) return '处置';
    return '${statuses[row['status']] ?? ''}${number(row['months']) > 0 ? ' · 分摊' : ''}';
  }

  Widget _amount(BuildContext context, Json row) {
    final amount = number(row['view_amount']);
    final credit =
        row['display_transfer_side'] == 1 ||
        row['direction'] == 'income' ||
        amount < 0;
    final prefix = row['status'] != 'actual'
        ? ''
        : credit
        ? '+'
        : row['direction'] == 'transfer' &&
              (model.filters['account_id'] ?? '').isEmpty
        ? ''
        : '−';
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        Amount(
          '$prefix${money(amount.abs())}',
          color: credit ? Theme.of(context).colorScheme.primary : null,
        ),
        if (amount != number(row['amount']))
          Muted('原额 ${money(row['amount'])}'),
      ],
    );
  }

  Widget _mobileRow(BuildContext context, Json row) => Column(
    children: [
      Material(
        color:
            divisionTint(context, model, row['division']) ?? Colors.transparent,
        borderRadius: BorderRadius.circular(8),
        child: InkWell(
          onTap: () =>
              perform(context, () => transactionDetail(context, model, row)),
          borderRadius: BorderRadius.circular(8),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Row(
              children: [
                _checkbox(row),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        transactionLabel(row),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                      Muted('${row['day']} · ${_category(row)}'),
                      Wrap(
                        spacing: 8,
                        runSpacing: 2,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          TransactionDirection(
                            row['direction'],
                            excluded: row['status'] == 'excluded',
                          ),
                          if (row['division'] != null ||
                              row['direction'] == 'expense' &&
                                  !flag(row['adjustment']))
                            DivisionLabel(model, row['division']),
                        ],
                      ),
                      Muted('${_account(row)} · ${_status(row)}'),
                    ],
                  ),
                ),
                const SizedBox(width: 6),
                Flexible(child: _amount(context, row)),
                const Icon(Icons.chevron_right, size: 17),
              ],
            ),
          ),
        ),
      ),
      const Divider(height: 1),
    ],
  );

  List<Widget> _cells(BuildContext context, Json row) => [
    _checkbox(row),
    Text(string(row['day'])),
    SizedBox(
      width: 130,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            transactionLabel(row),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
          if (string(row['merchant']).isNotEmpty &&
              string(row['note']).isNotEmpty)
            Text(
              string(row['note']),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
        ],
      ),
    ),
    Text(_category(row)),
    _division(row),
    Text(_account(row)),
    TransactionDirection(
      row['direction'],
      excluded: row['status'] == 'excluded',
    ),
    Text(_status(row)),
    _amount(context, row),
    TextButton(
      onPressed: () =>
          perform(context, () => transactionDetail(context, model, row)),
      child: const Text('详情'),
    ),
  ];
}

Future<void> editTransaction(
  BuildContext context,
  LedgerModel model, {
  Json? row,
  bool virtual = false,
}) async {
  final preset =
      row ??
      object(
        await model.api.call('/defaults', query: {'direction': 'expense'}),
      );
  if (!context.mounted) return;
  final originalDirection = string(row?['direction'] ?? 'expense');
  final originalStatus = virtual
      ? 'virtual'
      : string(row?['status'] ?? 'actual');
  final ended = string(row?['ended_month']).isNotEmpty;
  var requestNumber = 0;
  var monthsRevision = 0;
  var divisionChosen = row != null;
  var categoryChosen = false;
  var monthsChosen = false;
  var lastMerchant = string(row?['merchant']);
  Future<void>? pending;
  bool defaultsUnavailable = false;

  Future<void> defaults(Fields f, {bool merchantChange = false}) async {
    final request = ++requestNumber;
    final merchant = f.value('merchant');
    lastMerchant = merchant;
    defaultsUnavailable = false;
    try {
      final response = object(
        await model.api.call(
          '/defaults',
          query: {
            'direction': f.value('direction'),
            'merchant': merchant,
            'account_id': f.value('account_id'),
            'category_id': categoryChosen ? f.value('category_id') : '',
          },
        ),
      );
      if (request != requestNumber || !f.context.mounted) return;
      f.update(() {
        f.values['category_id'] = response['category_id'];
        if (!divisionChosen) f.values['division'] = response['division'];
        if (!monthsChosen || !merchantChange) {
          f.values['months'] = response['months'];
          monthsRevision++;
        }
      });
    } catch (error) {
      if (request == requestNumber) {
        defaultsUnavailable = true;
        message(context, error.toString());
      }
    }
  }

  final initial = <String, dynamic>{
    ...?row,
    'amount': row == null ? '' : yuan(row['amount']),
    'direction': originalDirection,
    'status': originalStatus,
    'category_id': preset['category_id'],
    'division': preset['division'],
    'account_id': preset['account_id'],
    'occurred_at': row?['local_time'] ?? nowLocal(),
    'reimbursement': row?['reimbursement'] ?? 'none',
    'months': preset['months'] ?? 0,
    'custom_amounts': array(row?['custom_amounts']).map(yuan).join(', '),
  };

  await showLedgerForm(
    context,
    row != null
        ? '编辑交易'
        : virtual
        ? '新建计划支出'
        : '记一笔',
    initial: initial,
    body: (f) {
      final direction = f.value('direction');
      final status = f.value('status');
      final expense = direction == 'expense';
      final transfer = direction == 'transfer';
      final actual = status == 'actual';
      final amount = double.tryParse(f.value('amount')) ?? 0;
      final months = number(f.values['months']);
      final threshold = number(
        object(model.data?['settings'])['amortization_hint'],
      );
      return stack([
        grid([
          f.text(
            'amount',
            '金额（元）',
            required: true,
            numeric: true,
            readOnly: ended,
            autofocus: !ended,
            changed: (_) => f.update(() {}),
          ),
          f.select(
            'direction',
            '交易方向',
            originalStatus == 'virtual'
                ? const {'expense': '支出'}
                : originalDirection == 'transfer'
                ? const {'transfer': '转账'}
                : directions,
            enabled: !ended,
            required: true,
            changed: (value) {
              categoryChosen = false;
              f.values['category_id'] = '';
              if (value != 'expense' && f.value('status') == 'virtual' ||
                  value == 'transfer') {
                f.values['status'] = 'actual';
              }
              pending = defaults(f);
            },
          ),
          if (!transfer)
            f.select(
              'category_id',
              '分类',
              model.categoryOptions(direction: direction),
              enabled: !ended,
              required: true,
              changed: (_) {
                categoryChosen = true;
                pending = defaults(f);
              },
            ),
          if (!transfer)
            f.select(
              'division',
              '划分',
              model.options(model.divisions),
              blank: '未划分',
              enabled: !ended,
              changed: (_) => divisionChosen = true,
            ),
          f.select(
            'account_id',
            '账户',
            model.options(model.accounts),
            enabled: !ended,
            required: true,
            changed: (_) {
              if (row == null) pending = defaults(f, merchantChange: true);
            },
          ),
          if (transfer)
            f.select(
              'destination_id',
              '转入账户',
              model.options(model.accounts),
              blank: '请选择',
              required: true,
            ),
          f.date(
            'occurred_at',
            '发生时间',
            time: true,
            required: true,
            readOnly: ended,
          ),
          f.text(
            'merchant',
            '商户 / 对方',
            max: 250,
            focusLost: () {
              if (row == null && lastMerchant != f.value('merchant'))
                pending = defaults(f, merchantChange: true);
            },
          ),
        ], minimum: 215),
        f.text('note', '备注', max: 1500, lines: 2),
        if (!transfer)
          ExpansionTile(
            key: const PageStorageKey('transaction-options'),
            initiallyExpanded:
                originalStatus != 'actual' || number(preset['months']) > 0,
            maintainState: true,
            title: const Text('账单状态、分摊与报销'),
            children: [
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 6),
                child: grid([
                  f.select(
                    'status',
                    '账单状态',
                    originalStatus == 'virtual'
                        ? const {'virtual': '虚拟'}
                        : {
                            'actual': '真实',
                            'excluded': '排除',
                            if (expense && row == null) 'virtual': '虚拟',
                          },
                    enabled: !ended,
                    required: true,
                  ),
                  if (expense && actual)
                    f.select(
                      'reimbursement',
                      '报销状态',
                      reimbursements,
                      enabled: !ended,
                    ),
                  if (expense && status != 'excluded')
                    f.text(
                      'months',
                      '分摊月数',
                      numeric: true,
                      readOnly: ended,
                      revision: monthsRevision,
                      changed: (_) {
                        monthsChosen = true;
                        f.update(() {});
                      },
                    ),
                  if (expense && status != 'excluded' && months > 0)
                    f.text(
                      'custom_amounts',
                      '前各月手动金额（元）',
                      hint: '逗号分隔，末月自动补齐',
                      readOnly: ended,
                    ),
                  if (expense && status == 'virtual') ...[
                    f.select('recurrence', '重复周期', const {
                      'month': '每月',
                      'year': '每年',
                    }, blank: '不重复'),
                    f.select(
                      'budget_id',
                      '指定预算包',
                      model.options(model.budgets),
                      blank: '按归集范围',
                    ),
                  ],
                ], minimum: 215),
              ),
            ],
          ),
        if (expense &&
            actual &&
            months == 0 &&
            amount * 100 >= threshold &&
            amount > 0)
          const Note('这笔支出达到长期采购提示金额，可在分摊设置中填写使用月数。'),
      ]);
    },
    submit: (values) async {
      // The submit button can be clicked while the merchant field still has focus.
      final merchantChanged =
          row == null && lastMerchant != string(values['merchant']);
      await pending;
      if (merchantChanged) {
        try {
          final response = object(
            await model.api.call(
              '/defaults',
              query: {
                'direction': string(values['direction']),
                'merchant': string(values['merchant']),
                'account_id': string(values['account_id']),
                'category_id': categoryChosen
                    ? string(values['category_id'])
                    : '',
              },
            ),
          );
          values['category_id'] = response['category_id'];
          if (!divisionChosen) values['division'] = response['division'];
          if (!monthsChosen) values['months'] = response['months'];
          defaultsUnavailable = false;
        } on LedgerError catch (error) {
          if (error.status == 401 || model.data == null) rethrow;
          defaultsUnavailable = true;
        }
      }
      final fields = {
        ...values,
        'division': string(values['division']).isEmpty
            ? null
            : values['division'],
        'custom_amounts': string(values['custom_amounts'])
            .split(RegExp(r'[,，\s]+'))
            .where((v) => v.isNotEmpty)
            .toList(),
        if (values['direction'] == 'transfer') 'status': 'actual',
      };
      if (defaultsUnavailable && row == null) {
        if (!divisionChosen) fields.remove('division');
        if (!monthsChosen) fields.remove('months');
        if (!categoryChosen) fields.remove('category_id');
      }
      await mutate(
        context,
        model,
        '/transactions${row == null ? '' : '/${row['id']}'}',
        row == null ? 'POST' : 'PUT',
        fields,
        row == null ? '交易已入账' : '交易已更新',
      );
    },
  );
}

Future<void> transactionDetail(
  BuildContext context,
  LedgerModel model,
  Json row,
) async {
  final id = string(row['id']);
  final sources = object(await model.api.call('/transactions/$id/sources'));
  if (!context.mounted) return;
  final expense =
      row['direction'] == 'expense' &&
      row['status'] == 'actual' &&
      selectable(row);
  final platform = string(row['platform']);
  Future<void> apply(String action, Json values, [String success = '已保存']) =>
      mutate(
        context,
        model,
        '/transactions/$id/$action',
        'POST',
        values,
        success,
      );
  await showLedgerForm(
    context,
    '交易详情',
    body: (f) {
      void follow(Future<void> Function() action) {
        Navigator.of(f.context).pop();
        unawaited(perform(context, action));
      }

      return stack([
        entry(
          transactionLabel(row),
          '${string(row['local_time']).replaceFirst('T', ' ')} · ${statuses[row['status']] ?? ''}',
          actions: [Amount(money(row['amount']), size: 22)],
        ),
        entry(
          model.categoryLabel(row['category_id']),
          model.division(row['division']),
          actions: [
            Text(
              row['destination_id'] == null
                  ? model.account(row['account_id'])
                  : '${model.account(row['account_id'])} 至 ${model.account(row['destination_id'])}',
            ),
          ],
        ),
        if (string(row['note']).isNotEmpty) Text(string(row['note'])),
        if (platform != 'manual')
          Muted(
            '来源 ${platforms[platform] ?? platform} ${string(row['source_file'])}'
            '${row['source_line'] == null ? '' : ' · 第 ${row['source_line']} 行'}'
            '${string(row['original_category']).isEmpty ? '' : ' · 原始分类 ${row['original_category']}'}',
          ),
        ...sourceDetails(
          records(sources['sources']),
          labels: object(sources['fields']),
        ),
        if (number(row['months']) > 0)
          Note(
            '使用周期 ${row['months']} 个月${row['ended_month'] == null ? '' : '，已于 ${row['ended_month']} 结束'}',
          ),
        if (row['reimbursement'] != 'none')
          Note(
            '${reimbursements[row['reimbursement']]} · 回款 ${money(row['reimbursement_total'])}',
          ),
        for (final refund in records(row['refunds']))
          entry(
            '退款 ${money(refund['amount'])}',
            '${localAt(refund['occurred_at'])} ${string(refund['note'])}',
            actions: [
              button(
                '删除退款',
                () => follow(
                  () => confirm(
                    context,
                    '删除退款',
                    '确认删除这笔退款？',
                    () => mutate(
                      context,
                      model,
                      '/refunds/${refund['id']}',
                      'DELETE',
                      null,
                      '退款已删除',
                    ),
                    warning: true,
                  ),
                ),
              ),
            ],
          ),
        Wrap(
          spacing: 7,
          runSpacing: 7,
          children: [
            if (!flag(row['adjustment']) && row['disposal_for'] == null)
              button(
                '编辑',
                () => follow(() => editTransaction(context, model, row: row)),
              ),
            if (row['status'] == 'virtual')
              button(
                '确认入账',
                () => follow(
                  () => confirm(
                    context,
                    '确认入账',
                    '将这笔计划支出确认入账？',
                    () => apply('confirm', {}, '已确认入账'),
                  ),
                ),
                primary: true,
              ),
            if (expense)
              button(
                '添加退款',
                () => follow(
                  () => showLedgerForm(
                    context,
                    '添加退款',
                    initial: {'occurred_at': nowLocal()},
                    body: (fields) => stack([
                      fields.text(
                        'amount',
                        '退款金额（元）',
                        required: true,
                        numeric: true,
                      ),
                      fields.date(
                        'occurred_at',
                        '到账时间',
                        time: true,
                        required: true,
                      ),
                      fields.text('note', '退款备注', lines: 2),
                    ]),
                    submit: (values) => apply('refund', values, '退款已关联'),
                  ),
                ),
              ),
            if (expense && row['reimbursement'] != 'none')
              button(
                '关联回款',
                () => follow(() => _reimbursement(context, model, id)),
              ),
            if (row['reimbursement_for'] != null)
              button(
                '解除报销关联',
                () => follow(
                  () => confirm(
                    context,
                    '解除报销关联',
                    '解除这笔收入与原支出的报销关联？',
                    () => mutate(
                      context,
                      model,
                      '/transactions/${row['reimbursement_for']}/unlink-reimbursement',
                      'POST',
                      {'income_id': id},
                    ),
                  ),
                ),
              ),
            if (expense &&
                number(row['months']) > 0 &&
                row['ended_month'] == null)
              button(
                '结束分摊',
                () => follow(
                  () => showLedgerForm(
                    context,
                    '结束长期采购分摊',
                    initial: {'date': model.today},
                    body: (f) => stack([
                      const Note('处置当月起的未摊余额计入处置当天。'),
                      f.date('date', '处置日期', required: true),
                    ]),
                    submit: (values) => apply('dispose', values),
                  ),
                ),
              ),
            if (row['recurrence'] != null)
              button(
                flag(row['recurrence_paused']) ? '恢复周期' : '暂停周期',
                () => follow(
                  () => confirm(
                    context,
                    '调整周期账单',
                    flag(row['recurrence_paused'])
                        ? '恢复周期生成规则？'
                        : '暂停后续周期账单生成？',
                    () => apply('recurrence', {
                      'paused': !flag(row['recurrence_paused']),
                    }),
                  ),
                ),
              ),
            button('操作记录', () => follow(() => _history(context, model, id))),
            if (row['disposal_for'] == null)
              button(
                '删除交易',
                () => follow(
                  () => confirm(
                    context,
                    '删除交易',
                    '删除后会同步更新余额与统计。',
                    () => mutate(
                      context,
                      model,
                      '/transactions/$id',
                      'DELETE',
                      null,
                      '交易已删除',
                    ),
                    warning: true,
                  ),
                ),
              ),
          ],
        ),
      ]);
    },
  );
}

Future<void> _reimbursement(
  BuildContext context,
  LedgerModel model,
  String id,
) async {
  final entries = records(
    await model.api.call('/receipts', query: {'expense': id}),
  );
  if (!context.mounted) return;
  if (entries.isEmpty)
    return showInfo(context, '关联报销回款', const Note('请先把报销回款记为收入。'));
  await showLedgerForm(
    context,
    '关联报销回款',
    initial: {'income_id': entries.first['id']},
    body: (f) => f.select('income_id', '选择收入流水', {
      for (final entry in entries)
        string(
          entry['id'],
        ): '${localAt(entry['occurred_at']).substring(0, 10)} · ${transactionLabel(entry)} · ${money(entry['amount'])}',
    }, required: true),
    submit: (values) => mutate(
      context,
      model,
      '/transactions/$id/reimbursement',
      'POST',
      values,
      '已关联回款',
    ),
  );
}

Future<void> _history(
  BuildContext context,
  LedgerModel model,
  String id,
) async {
  final entries = records(
    await model.api.call('/operations', query: {'id': id}),
  );
  if (!context.mounted) return;
  await showInfo(
    context,
    '操作记录',
    entries.isEmpty
        ? const EmptyState('暂无操作记录。')
        : stack([
            for (final entry in entries)
              ExpansionTile(
                title: Text(
                  '${localAt(entry['created_at'])} · ${const {'insert': '新增', 'update': '修改', 'delete': '删除'}[entry['action']] ?? entry['action']}',
                ),
                children: [
                  Align(
                    alignment: Alignment.centerLeft,
                    child: SelectableText(
                      const JsonEncoder.withIndent('  ')
                          .convert(jsonDecode(string(entry['changes']))),
                    ),
                  ),
                ],
              ),
          ]),
  );
}

Future<void> _batch(
  BuildContext context,
  LedgerModel model,
  List<Json> rows, {
  bool divisionOnly = false,
}) => showLedgerForm(
  context,
  divisionOnly ? '调整 ${rows.length} 笔支出的划分' : '批量编辑 ${rows.length} 笔交易',
  body: (f) => grid([
    if (!divisionOnly) ...[
      f.select('category_id', '分类', model.categoryOptions(), blank: '保持原分类'),
      f.select(
        'account_id',
        '账户',
        model.options(model.accounts),
        blank: '保持原账户',
      ),
    ],
    if (rows.every((row) => row['direction'] == 'expense'))
      f.select(
        'division',
        '划分',
        {...model.options(model.divisions), unassigned: '未划分'},
        blank: divisionOnly ? '请选择划分' : '保持原划分',
        required: divisionOnly,
      ),
  ], minimum: 205),
  submit: (values) async {
    await mutate(context, model, '/transactions/batch', 'POST', {
      ...values,
      if (values['division'] == unassigned) 'division': null,
      'ids': [for (final row in rows) row['id']],
    });
    model.selected.clear();
    model.repaint();
  },
);

Future<void> _merge(
  BuildContext context,
  LedgerModel model,
  List<Json> rows,
) => showLedgerForm(
  context,
  '合并两条交易',
  initial: {'main_id': rows.first['id']},
  body: (f) => stack([
    const Note('请选择要保留的主记录。被合并的流水会保留操作记录。'),
    f.select('main_id', '主记录', {
      for (final row in rows)
        string(
          row['id'],
        ): '${row['day']} · ${transactionLabel(row)} · ${money(row['amount'])}',
    }, required: true),
  ]),
  submit: (values) async {
    await mutate(context, model, '/transactions/merge', 'POST', {
      ...values,
      'other_id': rows.firstWhere(
        (row) => row['id'] != values['main_id'],
      )['id'],
    }, '交易已合并');
    model.selected.clear();
    model.repaint();
  },
);

List<Widget> sourceDetails(List<Json> sources, {Json labels = const {}}) => [
  for (final source in sources)
    ExpansionTile(
      title: Text('${source['source_file']} · 第 ${source['source_line']} 行'),
      subtitle: array(source['unmatched_info']).isEmpty
          ? null
          : Muted('${array(source['unmatched_info']).length} 列未匹配'),
      children: [
        for (final group in const {
          'mapped_fields': '原始账单字段',
          'unmatched_info': '未匹配信息',
        }.entries)
          if (records(source[group.key]).isNotEmpty)
            stack([
              Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  group.value,
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
              ledgerTable(
                const ['原始列', '内容'],
                [
                  for (final cell in records(source[group.key]))
                    [
                      SizedBox(
                        width: 150,
                        child: Text(
                          '${string(cell['header']).isEmpty ? '第 ${cell['column']} 列' : cell['header']}'
                          '${array(cell['fields']).where(labels.containsKey).isEmpty ? '' : '\n${array(cell['fields']).where(labels.containsKey).map((key) => labels[key]).join(' / ')}'}',
                        ),
                      ),
                      SizedBox(
                        width: 270,
                        child: SelectableText(
                          string(cell['value']).isEmpty
                              ? '—'
                              : string(cell['value']),
                        ),
                      ),
                    ],
                ],
                raw: true,
              ),
            ], gap: 5),
      ],
    ),
];
