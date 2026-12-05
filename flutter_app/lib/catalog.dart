import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'ledger.dart';
import 'matching_rules.dart';
import 'ui.dart';

class CatalogPage extends StatelessWidget {
  const CatalogPage(this.model, {super.key});
  final LedgerModel model;

  @override
  Widget build(BuildContext context) => stack([
    const PageTitle('账本设置', description: '维护账户、分类、划分、商户规则与备份。'),
    choices(catalogTabs, model.tab, (tab) {
      model.tab = tab;
      model.repaint();
    }),
    switch (model.tab) {
      'backup' => _Backup(model),
      'rules' => MatchingRules(model),
      _ => _CatalogList(model),
    },
  ], gap: 16);
}

class _CatalogList extends StatelessWidget {
  const _CatalogList(this.model);
  final LedgerModel model;

  @override
  Widget build(BuildContext context) {
    final kind = model.tab;
    final (label, title, icon, rows) = switch (kind) {
      'accounts' => (
        '账户',
        '账户余额',
        Icons.account_balance_wallet_outlined,
        model.accounts,
      ),
      'categories' => ('分类', '两级分类', Icons.category_outlined, model.categories),
      _ => ('划分', '划分', Icons.layers_outlined, model.divisions),
    };
    return Panel(
      title: title,
      icon: icon,
      actions: [
        if (kind == 'accounts')
          Muted(
            '合计 ${money(rows.fold<int>(0, (total, item) => total + number(item['balance'])))}',
          ),
        button(
          '新增$label',
          () => _editCatalog(context, model, kind),
          icon: Icons.add,
          primary: true,
        ),
      ],
      child: rows.isEmpty
          ? EmptyState('暂无$label。')
          : stack([
              for (final item in rows) ...[
                entry(
                  switch (kind) {
                    'categories' => model.categoryLabel(item['id']),
                    _ => string(item['name']),
                  },
                  switch (kind) {
                    'accounts' =>
                      '${item['type']} · 当前余额 ${money(item['balance'])}',
                    'categories' =>
                      '${directions[item['direction']] ?? ''}'
                          '${item['default_division'] == null ? '' : ' · 默认建议 ${model.division(item['default_division'])}'}'
                          '${number(item['months']) == 0 ? '' : ' · 使用 ${item['months']} 个月'}',
                    _ => '排序 ${item['sort_order']}',
                  },
                  leading: kind == 'divisions'
                      ? Icon(
                          Icons.circle,
                          size: 13,
                          color: catalogColor(item['color']),
                        )
                      : null,
                  actions: [
                    if (kind == 'accounts')
                      button('校准', () => _reconcile(context, model, item)),
                    button(
                      '编辑',
                      () => _editCatalog(context, model, kind, item),
                    ),
                  ],
                ),
                const Divider(height: 1),
              ],
            ], gap: 2),
    );
  }
}

Future<void> _editCatalog(
  BuildContext context,
  LedgerModel model,
  String kind, [
  Json? item,
]) {
  final label = catalogTabs[kind]!;
  final maxOrder = model.divisions.fold(
    0,
    (max, row) =>
        number(row['sort_order']) > max ? number(row['sort_order']) : max,
  );
  final originalDirection = string(item?['direction'] ?? 'expense');
  final initial = <String, dynamic>{
    ...?item,
    if (kind == 'accounts') ...{
      'type': item?['type'] ?? '现金',
      'opening': item == null ? '0' : yuan(item['opening']),
    },
    if (kind == 'categories') ...{
      'direction': originalDirection,
      'months': item?['months'] ?? 0,
    },
    if (kind == 'divisions') ...{
      'color': item?['color'] ?? '#2e7655',
      'sort_order': item?['sort_order'] ?? (maxOrder + 10).clamp(0, 9999),
    },
  };
  return showLedgerForm(
    context,
    '${item == null ? '新增' : '编辑'}$label',
    initial: initial,
    body: (f) {
      final fields = switch (kind) {
        'accounts' => [
          f.text('name', '名称', required: true, max: 40),
          f.select('type', '类型', {
            for (final type in array(model.data?['account_types']))
              string(type): string(type),
          }, required: true),
          f.text('opening', '初始余额（元）', required: true, numeric: true),
        ],
        'categories' => [
          f.text('name', '名称', required: true, max: 40),
          f.select(
            'direction',
            '方向',
            const {'expense': '支出', 'income': '收入'},
            enabled: item == null,
            required: true,
            changed: (_) => f.values['parent_id'] = '',
          ),
          f.select(
            'parent_id',
            '所属大类',
            model.categoryOptions(
              direction: f.value('direction'),
              roots: true,
              exclude: item?['id'],
            ),
            blank: '设为大类',
          ),
          f.select(
            'default_division',
            '划分建议（可选）',
            model.options(model.divisions),
            blank: '不设默认建议',
          ),
          if (f.value('direction') == 'expense')
            f.text('months', '默认使用月数', numeric: true),
        ],
        _ => [
          f.text('name', '名称', required: true, max: 40),
          f.text(
            'color',
            '颜色（#RRGGBB）',
            required: true,
            max: 7,
            revision: number(f.values['color_revision']),
            changed: (_) => f.update(() {}),
          ),
          f.text('sort_order', '排序（数字越小越靠前）', required: true, numeric: true),
        ],
      };
      return stack([
        grid(fields, minimum: 225),
        if (kind == 'categories')
          ExpansionTile(
            title: const Text('分类图标'),
            subtitle: Muted(
              f.value('icon').isEmpty ? '自动匹配' : model.glyph(f.value('icon')),
            ),
            children: [
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: choices(
                  {
                    '': '自动匹配',
                    for (final icon in model.icons)
                      string(icon['id']): '${icon['glyph']} ${icon['label']}',
                  },
                  f.value('icon'),
                  (value) => f.set('icon', value),
                ),
              ),
            ],
          ),
        if (kind == 'divisions') ...[
          Row(
            children: [
              Icon(Icons.circle, color: catalogColor(f.value('color'))),
              const SizedBox(width: 7),
              const Text('颜色预览'),
            ],
          ),
          Wrap(
            spacing: 9,
            runSpacing: 8,
            children: [
              for (final color in const [
                '#2e7655',
                '#5b8264',
                '#ac7b44',
                '#a66055',
                '#527fa0',
                '#786a98',
                '#657474',
              ])
                Tooltip(
                  message: color,
                  child: IconButton.outlined(
                    onPressed: () => f.update(() {
                      f.values['color'] = color;
                      f.values['color_revision'] =
                          number(f.values['color_revision']) + 1;
                    }),
                    icon: Icon(Icons.circle, color: catalogColor(color)),
                  ),
                ),
            ],
          ),
        ],
      ]);
    },
    submit: (values) async {
      final fields = {
        ...values,
        if (kind == 'categories' && values['direction'] == 'income')
          'months': 0,
      }..remove('color_revision');
      await mutate(
        context,
        model,
        '/catalog/$kind${item == null ? '' : '/${item['id']}'}',
        item == null ? 'POST' : 'PUT',
        fields,
      );
    },
  );
}

Future<void> _reconcile(BuildContext context, LedgerModel model, Json item) =>
    showLedgerForm(
      context,
      '校准账户余额',
      initial: {'balance': yuan(item['balance']), 'occurred_at': nowLocal()},
      body: (f) => stack([
        Note('${item['name']} · 当前余额 ${money(item['balance'])}。差额将记为余额校准。'),
        grid([
          f.text('balance', '实际余额（元）', required: true, numeric: true),
          f.date('occurred_at', '校准时间', time: true, required: true),
        ], minimum: 220),
      ]),
      submit: (values) => mutate(
        context,
        model,
        '/accounts/${item['id']}/reconcile',
        'POST',
        values,
        '余额已校准',
      ),
    );

class _Backup extends StatelessWidget {
  const _Backup(this.model);
  final LedgerModel model;

  @override
  Widget build(BuildContext context) {
    final settings = object(model.data?['settings']);
    final dates = array(model.data?['snapshots']);
    return stack([
      grid([
        Panel(
          title: '备份与导出',
          icon: Icons.download_outlined,
          child: stack([
            const Muted('加密包包含完整 JSON 和各表 CSV，导出时单独设置口令。'),
            Align(
              alignment: Alignment.centerLeft,
              child: button(
                '导出加密包',
                () => _encrypted(context, model),
                primary: true,
              ),
            ),
            const Note('明文 CSV 和 Excel 导出后将失去加密保护。', warning: true),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                button('导出 CSV', () => _plain(context, model, 'csv')),
                button('导出 Excel', () => _plain(context, model, 'xlsx')),
              ],
            ),
          ]),
        ),
        Panel(
          title: '账本偏好',
          icon: Icons.settings_outlined,
          child: entry(
            '长期采购提示阈值',
            money(settings['amortization_hint']),
            actions: [
              button(
                '编辑',
                () => showLedgerForm(
                  context,
                  '长期采购提示阈值',
                  initial: {
                    'amortization_hint': yuan(settings['amortization_hint']),
                  },
                  body: (f) => f.text(
                    'amortization_hint',
                    '金额（元）',
                    required: true,
                    numeric: true,
                  ),
                  submit: (values) =>
                      mutate(context, model, '/settings', 'PUT', values),
                ),
              ),
            ],
          ),
        ),
      ]),
      Panel(
        title: '每日加密快照',
        icon: Icons.history,
        actions: const [Muted('最多保留 14 份')],
        child: dates.isEmpty
            ? const EmptyState('暂无快照。')
            : stack([
                for (final day in dates)
                  entry(
                    string(day),
                    '',
                    actions: [
                      button(
                        '恢复快照',
                        () => _restore(context, model, string(day)),
                      ),
                    ],
                  ),
              ], gap: 3),
      ),
    ], gap: 15);
  }
}

Future<void> _encrypted(BuildContext context, LedgerModel model) =>
    showLedgerForm(
      context,
      '导出加密备份',
      submitLabel: '下载加密包',
      body: (f) => f.text(
        'password',
        '独立导出口令',
        required: true,
        secret: true,
        min: 8,
        max: 128,
        autofill: AutofillHints.newPassword,
      ),
      submit: (values) async {
        await model.api.call(
          '/backup/encrypted',
          method: 'POST',
          body: values,
          download: 'Remi-backup.nmb',
        );
      },
    );

Future<void> _plain(BuildContext context, LedgerModel model, String format) =>
    showLedgerForm(
      context,
      '导出明文流水',
      submitLabel: '确认导出',
      body: (_) => const Note('下载的账单文件不再受加密保护。确定要继续吗？', warning: true),
      submit: (_) async {
        await model.api.call(
          '/backup/plain',
          method: 'POST',
          body: {'format': format, 'confirmed': true},
          download: 'Remi-transactions.$format',
        );
      },
    );

Future<void> _restore(BuildContext context, LedgerModel model, String date) =>
    showLedgerForm(
      context,
      '恢复加密快照',
      submitLabel: '恢复快照',
      body: (f) => stack([
        Note('恢复 $date 的快照会覆盖当前账本。当前数据会先保存成 before-restore.nm。', warning: true),
        f.text('password', '账本口令', required: true, secret: true, max: 128),
      ]),
      submit: (values) async {
        await model.api.call(
          '/backup/restore',
          method: 'POST',
          body: {...values, 'date': date, 'confirmed': true},
        );
        model.clear('已恢复快照，请重新解锁');
      },
    );
