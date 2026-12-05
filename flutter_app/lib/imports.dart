import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'import_preview.dart';
import 'ledger.dart';
import 'matching_rules.dart';
import 'transactions.dart';
import 'ui.dart';

class ImportPage extends StatefulWidget {
  const ImportPage(this.model, {super.key});
  final LedgerModel model;

  @override
  State<ImportPage> createState() => _ImportPageState();
}

class _ImportPageState extends State<ImportPage> {
  final form = GlobalKey<FormState>();
  final settings = <String, dynamic>{};
  StatementFile? file;
  bool busy = false;
  String error = '';

  LedgerModel get model => widget.model;

  Future<void> pick() async {
    final result = await StatementFile.pick();
    if (mounted && result != null)
      setState(() {
        file = result;
        error = '';
      });
  }

  Future<void> preview() async {
    if (busy || !form.currentState!.validate()) return;
    final selected = file;
    if (selected == null) {
      setState(() => error = '请选择账单文件');
      return;
    }
    setState(() {
      busy = true;
      error = '';
    });
    try {
      await _previewFlow(context, model, selected, {...settings});
    } catch (failure) {
      if (mounted) setState(() => error = failure.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final history = model.importHistory;
    final candidates = records(history['pending']);
    final reports = records(history['reports']);
    final f = Fields(context, settings, setState);
    return stack([
      const PageTitle(
        '导入账单',
        description: '支持微信支付、支付宝、京东白条，也可手动映射 CSV、TSV 或 Excel。',
      ),
      grid([
        Panel(
          title: '上传文件',
          icon: Icons.file_upload_outlined,
          child: Form(
            key: form,
            child: IgnorePointer(
              ignoring: busy,
              child: stack([
                Wrap(
                  spacing: 9,
                  runSpacing: 6,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    button(
                      '选择账单文件',
                      () => perform(context, pick),
                      icon: Icons.attach_file,
                    ),
                    Muted(file?.name ?? '尚未选择文件'),
                  ],
                ),
                grid([
                  f.select(
                    'account_id',
                    '入账账户',
                    model.options(model.accounts),
                    blank: '自动选择',
                  ),
                  f.text('header_line', '表头行号（可选）', numeric: true),
                  f.date('start', '只导入自（可选）'),
                  f.date('end', '只导入到（可选）'),
                ], minimum: 182),
                Wrap(
                  spacing: 7,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    SizedBox(width: 145, child: f.check('custom', '手动映射列')),
                    button(
                      '匹配规则',
                      () => showLedgerForm(
                        context,
                        '导入匹配规则',
                        width: 860,
                        body: (_) => MatchingRules(
                          model,
                          initialAccount: f.value('account_id'),
                        ),
                      ),
                    ),
                    button(
                      '最近一年',
                      () => setState(() {
                        settings['start'] = priorYear(model.today);
                        settings['end'] = model.today;
                      }),
                    ),
                  ],
                ),
                if (error.isNotEmpty) Note(error, warning: true),
                Align(
                  alignment: Alignment.centerLeft,
                  child: button(
                    busy ? '正在读取…' : '识别并预览',
                    busy ? null : preview,
                    primary: true,
                  ),
                ),
              ]),
            ),
          ),
        ),
        Panel(
          title: '疑似重复${candidates.isEmpty ? '' : ' · ${candidates.length}'}',
          icon: Icons.rule_outlined,
          child: candidates.isEmpty
              ? const EmptyState('当前没有待确认的记录。')
              : stack([
                  for (final item in candidates)
                    entry(
                      transactionLabel(object(item['payload'])),
                      '${localAt(object(item['payload'])['occurred_at'])}'
                      ' · ${money(object(item['payload'])['amount'])}'
                      ' · ${model.account(object(item['payload'])['account_id'])}',
                      actions: [
                        button('对比确认', () => _review(context, model, item)),
                      ],
                    ),
                ]),
        ),
      ]),
      Panel(
        title: '导入历史',
        icon: Icons.history,
        child: reports.isEmpty
            ? const EmptyState('还没有导入记录。')
            : stack([for (final item in reports) _report(model, item)], gap: 4),
      ),
    ], gap: 16);
  }
}

Widget _report(LedgerModel model, Json item) {
  final report = object(item['report']);
  final review = object(item['review']);
  final name = platforms[item['platform']] ?? string(item['platform']);
  return ExpansionTile(
    title: Text(
      '${report['filename']} · $name · ${model.account(report['account_id'])}',
    ),
    childrenPadding: const EdgeInsets.fromLTRB(15, 0, 15, 10),
    children: [
      Align(
        alignment: Alignment.centerLeft,
        child: Muted(
          '新增 ${number(report['new'])} · 跳过重复 ${number(report['duplicate'])}'
          ' · 补存来源信息 ${number(report['enriched'])} · 待确认 ${number(review['open'])}'
          ' · 确认为同一笔 ${number(review['same'])} · 确认为两笔 ${number(review['distinct'])}'
          ' · 异常 ${number(report['errors'])}',
        ),
      ),
      ..._errorRows(records(report['error_details'])),
    ],
  );
}

List<Widget> _errorRows(List<Json> errors) => [
  for (final item in errors)
    entry('第 ${item['line']} 行', string(item['error'])),
];

Future<Json> _read(
  LedgerModel model,
  StatementFile file,
  Json settings,
) async => object(
  await model.api.call(
    '/import/preview',
    method: 'POST',
    body: file.upload(settings),
  ),
);

Future<void> _previewFlow(
  BuildContext context,
  LedgerModel model,
  StatementFile file,
  Json settings,
) async {
  var meta = await _read(model, file, settings);
  while (context.mounted) {
    if (!flag(meta['needs_mapping'])) {
      final adjust = await _confirmPreview(context, model, meta);
      if (!adjust || !context.mounted) return;
    }
    final next = await _mapping(context, model, file, settings, meta);
    if (next == null) return;
    (settings, meta) = next;
  }
}

Future<bool> _confirmPreview(
  BuildContext context,
  LedgerModel model,
  Json meta,
) async {
  var adjust = false;
  final counts = object(meta['counts']);
  final errors = records(meta['errors']);
  await showLedgerForm(
    context,
    '确认导入账单',
    width: 1160,
    submitLabel: '确认导入',
    body: (f) => stack([
      Note(
        '${meta['filename']} · ${meta['platform_label']} · ${meta['encoding']}'
        ' · 表头第 ${meta['header_line']} 行 · ${model.account(meta['account_id'])}',
      ),
      grid([
        for (final pair in const {
          'new': '新增',
          'duplicate': '跳过重复',
          'pending': '疑似重复',
        }.entries)
          entry(
            pair.value,
            '',
            actions: [Amount('${number(counts[pair.key])}')],
          ),
        entry(
          '异常 · 范围外 ${number(meta['outside'])} 行',
          '',
          actions: [Amount('${number(meta['error_count'])}')],
        ),
      ], minimum: 185),
      ImportPreviewRows(
        model: model,
        previewId: string(meta['preview_id']),
        samples: records(meta['samples']),
        accountId: string(meta['account_id']),
        canSaveMapping: flag(meta['can_configure_preview_mapping']),
      ),
      if (errors.isNotEmpty)
        ExpansionTile(title: const Text('查看异常行'), children: _errorRows(errors)),
      Align(
        alignment: Alignment.centerLeft,
        child: button('调整列映射', () {
          adjust = true;
          Navigator.of(f.context).pop();
        }),
      ),
    ]),
    submit: (_) async {
      final result = object(
        await model.api.call(
          '/import/commit',
          method: 'POST',
          body: {'preview_id': meta['preview_id']},
        ),
      );
      final success =
          '已导入 ${result['new']} 笔，跳过 ${result['duplicate']} 笔，待确认 ${result['pending']} 笔'
          '${number(result['enriched']) > 0 ? '，补存来源信息 ${result['enriched']} 笔' : ''}';
      try {
        await model.refresh();
        message(
          context,
          model.loadError.isEmpty
              ? success
              : '$success。页面刷新失败，${model.loadError}',
        );
      } catch (error) {
        if (model.data != null) message(context, '$success。页面刷新失败，$error');
      }
    },
  );
  return adjust;
}

Future<(Json, Json)?> _mapping(
  BuildContext context,
  LedgerModel model,
  StatementFile file,
  Json settings,
  Json meta,
) async {
  final fields = records(meta['fields']);
  final rawHeaders = array(meta['headers']);
  final mapping = object(meta['mapping']);
  final sample = records(meta['sample_rows']);
  final columns = {
    for (var index = 0; index < rawHeaders.length; index++)
      '$index':
          '${index + 1} · ${string(rawHeaders[index]).isEmpty ? '无表头' : rawHeaders[index]}',
  };
  final builtin = string(meta['builtin_label']);
  (Json, Json)? next;
  await showLedgerForm(
    context,
    '映射账单列',
    width: 930,
    submitLabel: '预览账单',
    initial: {
      for (final field in fields)
        string(field['key']): string(mapping[field['key']]),
      'default_direction':
          settings['default_direction'] ?? mapping['_default_direction'] ?? '',
      'platform': settings['platform'] ?? meta['platform'] ?? '',
      'save_template': flag(settings['save_template']),
    },
    body: (f) => stack([
      Note(
        '${meta['filename']} · 表头第 ${meta['header_line']} 行${builtin.isEmpty ? '' : ' · $builtin'}',
      ),
      const Text('原始账单样本', style: TextStyle(fontWeight: FontWeight.w700)),
      if (sample.isEmpty)
        const Muted('表头下方没有可预览的数据。')
      else
        ledgerTable(
          ['原始行号', ...columns.values],
          [
            for (final row in sample)
              [
                Text(string(row['line'])),
                for (var i = 0; i < columns.length; i++)
                  SizedBox(
                    width: 150,
                    child: SelectableText(
                      i < array(row['cells']).length
                          ? string(array(row['cells'])[i])
                          : '—',
                    ),
                  ),
              ],
          ],
          raw: true,
        ),
      const Note('未映射的列会随交易保存在「未匹配信息」。'),
      grid(
        [
          for (final field in fields)
            f.select(
              string(field['key']),
              string(field['label']),
              columns,
              blank: '不映射',
            ),
          f.select('default_direction', '未映射时的默认方向', const {
            'expense': '支出',
            'income': '收入',
          }, blank: '请选择'),
          if (builtin.isEmpty) ...[
            f.text('platform', '自定义平台名称', max: 40),
            f.check('save_template', '保存此列映射'),
          ],
        ],
        minimum: 220,
        count: 3,
      ),
    ]),
    submit: (values) async {
      final updated = {
        ...settings,
        'mapping': {
          for (final field in fields)
            if (string(values[field['key']]).isNotEmpty)
              string(field['key']): number(values[field['key']]),
        },
        'default_direction': values['default_direction'],
        if (builtin.isEmpty) 'platform': values['platform'],
        if (builtin.isEmpty) 'save_template': values['save_template'],
      };
      final preview = await _read(model, file, updated);
      next = (updated, preview);
    },
  );
  return next;
}

Future<void> _review(BuildContext context, LedgerModel model, Json item) {
  final row = object(item['payload']);
  final candidates = records(item['candidates']);
  final canKeepImported = flag(model.importHistory['can_keep_imported']);
  return showLedgerForm(
    context,
    '对比疑似重复流水',
    width: 1050,
    initial: {'transaction_id': candidates.firstOrNull?['id']},
    submitLabel: '确认保留',
    body: (f) {
      final candidate = candidates
          .where((row) => row['id'] == f.value('transaction_id'))
          .firstOrNull;
      final selected = f.value('keep');
      Widget keep(String value, String label, {bool enabled = true}) =>
          ChoiceChip(
            label: Text(label),
            selected: selected == value,
            onSelected: enabled
                ? (checked) => f.set('keep', checked ? value : '')
                : null,
          );
      return stack([
        if (candidate != null)
          const Muted('同一笔交易请选择要保留的记录，两笔不同交易请选择「保留两条」。')
        else
          const Muted('疑似重复的账本记录已不存在，可以直接导入这条流水。'),
        if (candidates.length > 1)
          f.select('transaction_id', '切换要对比的账本记录', {
            for (final option in candidates)
              string(
                option['id'],
              ): '${localAt(option['occurred_at'])} · ${transactionLabel(option)}'
                  ' · ${money(option['amount'])} · ${model.account(option['account_id'])}',
          }, changed: (_) => f.set('keep', '')),
        if (candidate != null)
          Muted(
            row['review_basis'] == 'same_source_values'
                ? '原始交易时间、金额和收支方向一致，两条流水的单号来自不同平台。'
                : '这笔由旧规则标记。当前规则要求原始交易时间精确到秒、金额和收支方向一致。',
          ),
        ledgerTable(
          const ['记录', '交易时间', '商户 / 备注', '金额', '收支', '账户 / 来源', '分类 / 划分'],
          [
            if (candidate != null)
              _reviewCells(model, candidate, keep('ledger', '保留账本记录')),
            _reviewCells(
              model,
              row,
              candidate == null
                  ? keep('both', '导入这条')
                  : keep('imported', '保留导入记录', enabled: canKeepImported),
            ),
          ],
          rowTint: (index) =>
              (index == 0 && candidate != null
                  ? selected == 'ledger'
                  : selected == 'imported' || selected == 'both')
              ? Theme.of(f.context).colorScheme.primaryContainer
                    .withValues(alpha: .35)
              : null,
        ),
        if (candidate != null)
          Align(alignment: Alignment.centerLeft, child: keep('both', '保留两条')),
        if (selected == 'imported') const Note('将用导入记录更新这笔账本流水，账本里只保留一笔。'),
        if (candidate != null && !canKeepImported)
          const Muted('重启知余服务后可以保留导入记录。'),
        ...sourceDetails(records(row['source_rows'])),
      ]);
    },
    submit: (values) async {
      final selected = string(values['keep']);
      if (selected.isEmpty) throw const LedgerError('请选择要保留的记录');
      final candidate = candidates
          .where((row) => row['id'] == values['transaction_id'])
          .firstOrNull;
      await mutate(context, model, '/import/pending/${item['id']}', 'POST', {
        'decision': selected == 'both' ? 'distinct' : 'same',
        if (selected != 'both' && candidate != null) ...{
          'keep': selected,
          'transaction_id': candidate['id'],
          if (candidate.containsKey('modified_seq'))
            'candidate_revision': candidate['modified_seq'],
        },
      }, '已完成确认');
    },
  );
}

List<Widget> _reviewCells(LedgerModel model, Json row, Widget choice) {
  final merchant = string(row['merchant']);
  final note = string(row['note']);
  final platform = string(row['platform']);
  return [
    choice,
    Text(localAt(row['occurred_at']).replaceFirst(' ', '\n')),
    SizedBox(
      width: 142,
      child: Tooltip(
        message: [merchant, note].where((value) => value.isNotEmpty).join('\n'),
        child: Text(
          [
            merchant.isEmpty && note.isEmpty ? '—' : merchant,
            note,
          ].where((value) => value.isNotEmpty).join('\n'),
          maxLines: 3,
          overflow: TextOverflow.ellipsis,
        ),
      ),
    ),
    Amount(money(row['amount']), size: 14),
    TransactionDirection(
      row['direction'],
      excluded: row['status'] == 'excluded',
    ),
    SizedBox(
      width: 100,
      child: Text(
        '${model.account(row['account_id'])}\n${platforms[platform] ?? (platform == 'manual' ? '手工录入' : platform)}',
        maxLines: 3,
        overflow: TextOverflow.ellipsis,
      ),
    ),
    SizedBox(
      width: 116,
      child: Text(
        '${model.categoryLabel(row['category_id'])}\n${model.division(row['division'])}',
        maxLines: 3,
        overflow: TextOverflow.ellipsis,
      ),
    ),
  ];
}
