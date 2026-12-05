import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'ledger.dart';
import 'ui.dart';

class BudgetPage extends StatelessWidget {
  const BudgetPage(this.model, {super.key});
  final LedgerModel model;

  @override
  Widget build(BuildContext context) {
    final reports = records(model.report['budgets']);
    final add = button(
      '新建预算包',
      () => editBudget(context, model),
      icon: Icons.add,
      primary: true,
    );
    return stack([
      PageTitle('预算包', description: '查看额度、计划占用和剩余可花。', actions: [add]),
      filterBar(context, model),
      if (reports.isEmpty)
        Panel(
          title: '预算进度',
          child: EmptyState('当前区间没有预算进度。', action: add),
        )
      else
        grid([
          for (final item in reports) BudgetCard(model, item, detailed: true),
        ]),
      Panel(
        title: '管理预算包',
        child: model.budgets.isEmpty
            ? const EmptyState('暂无预算包。')
            : stack([
                for (final item in model.budgets)
                  entry(
                    string(item['name']),
                    '${flag(item['enabled']) ? '启用' : '暂停'} · ${money(item['amount'])}',
                    actions: [
                      button('编辑', () => editBudget(context, model, item)),
                    ],
                  ),
              ]),
      ),
    ], gap: 16);
  }
}

class BudgetCard extends StatelessWidget {
  const BudgetCard(
    this.model,
    this.item, {
    super.key,
    this.detailed = false,
    this.onEdit,
  });

  final LedgerModel model;
  final Json item;
  final bool detailed;
  final VoidCallback? onEdit;

  @override
  Widget build(BuildContext context) {
    final period = budgetPeriods[item['period']] ?? '';
    final allowance = number(item['allowance']);
    final used = number(item['used']);
    final reserved = number(item['reserved']);
    final remaining = number(item['remaining']);
    final carry = number(item['carry_amount']);
    final forecast = item['forecast'] as num?;
    final over = remaining < 0;
    final colors = Theme.of(context).colorScheme;
    final ratio = allowance > 0
        ? ((used + reserved) / allowance).clamp(0.0, 1.0).toDouble()
        : (used + reserved > 0 ? 1.0 : 0.0);
    final estimate = forecast != null && forecast > allowance && allowance > 0
        ? ' · 预计超 ${((forecast / allowance - 1) * 100).round()}%'
        : '';
    final content = stack([
      Wrap(
        spacing: 8,
        runSpacing: 4,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Amount(money(used), size: 23),
          Muted('/ ${money(allowance)} $period额度${over ? ' · 超支' : ''}'),
        ],
      ),
      LinearProgressIndicator(
        borderRadius: BorderRadius.circular(10),
        value: ratio,
        minHeight: 7,
        color: over ? colors.error : colors.primary,
        semanticsLabel: '${item['name']}额度占用',
      ),
      Wrap(
        spacing: 12,
        runSpacing: 4,
        children: [
          Text(
            '剩余 ${money(remaining)}',
            style: TextStyle(
              color: over ? colors.error : colors.primary,
              fontWeight: FontWeight.w700,
            ),
          ),
          if (reserved != 0) Muted('计划占用 ${money(reserved)}'),
          if (carry != 0) Muted('结转 ${money(carry)}'),
        ],
      ),
      if (detailed) ...[
        Muted('${item['start']} 至 ${item['end']}'),
        if (forecast != null)
          Note(
            '预计月末 ${money(forecast)}$estimate',
            warning: forecast > allowance,
          ),
        if (over)
          grid([
            _ranking(
              '超支包分类排行',
              array(item['category_spending']),
              model.categoryLabel,
            ),
            _ranking(
              '超支包划分排行',
              array(item['division_spending']),
              model.division,
            ),
          ], minimum: 175),
      ],
    ], gap: 9);
    return detailed
        ? Panel(
            title: string(item['name']),
            icon: Icons.savings_outlined,
            child: content,
          )
        : Padding(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: stack([
              entry(
                string(item['name']),
                onEdit == null ? '' : '${item['start']} 至 ${item['end']}',
                actions: [if (onEdit != null) button('编辑', onEdit)],
              ),
              content,
            ], gap: 6),
          );
  }

  Widget _ranking(
    String title,
    List<dynamic> items,
    String Function(Object?) label,
  ) => items.isEmpty
      ? const SizedBox.shrink()
      : stack([
          Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
          for (final item in items)
            entry(
              label(item[0]),
              '',
              actions: [Amount(money(item[1]), size: 14)],
            ),
        ], gap: 4);
}

Future<void> editBudget(
  BuildContext context,
  LedgerModel model, [
  Json? item,
]) => showLedgerForm(
  context,
  item == null ? '新建预算包' : '编辑预算包',
  initial: {
    ...?item,
    'amount': item == null ? '' : yuan(item['amount']),
    'period': item?['period'] ?? 'month',
    'start_date': item?['start_date'] ?? '${model.today.substring(0, 7)}-01',
    'enabled': item == null || flag(item['enabled']),
  },
  body: (f) => stack([
    grid([
      f.text('name', '名称', required: true, max: 40),
      f.text('amount', '额度（元）', required: true, numeric: true),
      f.select('period', '周期', budgetPeriods, required: true),
      f.date('start_date', '生效日期', required: true),
      if (f.value('period') == 'custom')
        f.date('end_date', '结束日期', required: true),
    ], minimum: 205),
    const Note('归集范围留空时，统计对应维度的全部记录。'),
    f.multi(
      'category_ids',
      '归集分类',
      model.categoryOptions(direction: 'expense'),
    ),
    f.multi('divisions', '归集划分', model.options(model.divisions)),
    f.multi('account_ids', '归集账户', model.options(model.accounts)),
    f.check('carry', '结转上期余额或超支', enabled: f.value('period') != 'custom'),
    f.check('enabled', '启用预算包'),
  ]),
  submit: (values) async {
    final fields = {
      ...values,
      for (final name in ['category_ids', 'account_ids', 'divisions'])
        name: array(values[name]),
      if (values['period'] == 'custom') 'carry': false,
    };
    await mutate(
      context,
      model,
      '/catalog/budgets${item == null ? '' : '/${item['id']}'}',
      item == null ? 'POST' : 'PUT',
      fields,
    );
  },
);
