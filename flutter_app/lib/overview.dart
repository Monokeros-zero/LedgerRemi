import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'budget.dart';
import 'ledger.dart';
import 'transactions.dart';
import 'ui.dart';

class LedgerOverview extends StatefulWidget {
  const LedgerOverview(this.model, {super.key});
  final LedgerModel model;

  @override
  State<LedgerOverview> createState() => _LedgerOverviewState();
}

class _LedgerOverviewState extends State<LedgerOverview> {
  String _trend = 'expense';
  String _balanceAccount = '';

  @override
  Widget build(BuildContext context) {
    final model = widget.model;
    final report = model.report;
    final series = records(report['series']);
    final grain = string(report['trend_grain']);
    final grainLabel =
        const {'day': '按日', 'month': '按月', 'year': '按年'}[grain] ?? '按月';
    final balanceAccount =
        model.accounts.any((row) => row['id'] == _balanceAccount)
        ? _balanceAccount
        : '';
    final roots = model.categories
        .where((item) => item['parent_id'] == null)
        .toList();
    final labels = [for (final point in series) _axisLabel(point, grain)];
    final merchants = array(report['merchants']);
    var running = 0;

    return stack([
      PageTitle(
        '账本总览',
        actions: [
          button(
            '记一笔',
            () => perform(context, () => editTransaction(context, model)),
            icon: Icons.add,
            primary: true,
          ),
        ],
      ),
      OverviewMetrics(
        model,
        balanceAccount: balanceAccount,
        onBalanceAccount: (value) {
          setState(() => _balanceAccount = value);
        },
      ),
      filterBar(context, model, includeDay: false),
      grid(
        [
          stack([
            Panel(
              title: '趋势',
              icon: Icons.bar_chart_rounded,
              actions: [
                choices(
                  const {
                    'expense': '净支出',
                    'running': '累计净支出',
                    'balance': '余额走势',
                  },
                  _trend,
                  (value) => setState(() => _trend = value),
                ),
              ],
              child: stack([
                if (_trend == 'expense') ...[
                  Wrap(
                    spacing: 12,
                    runSpacing: 6,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Muted(grainLabel),
                      choices(
                        const {'total': '合计', 'stack': '分类堆叠'},
                        model.trendStack ? 'stack' : 'total',
                        (value) =>
                            setState(() => model.trendStack = value == 'stack'),
                      ),
                    ],
                  ),
                  _Bars(
                    series,
                    roots,
                    labels: labels,
                    keyName: 'categories',
                    stacked: model.trendStack,
                  ),
                ] else if (_trend == 'running') ...[
                  Muted(grainLabel),
                  _Lines(
                    labels: labels,
                    groups: [
                      [
                        for (final point in series)
                          running += number(point['amount']),
                      ],
                    ],
                  ),
                  Muted(
                    '日均 ${money(report['daily_average'])} · 环比 ${_delta(report['expense'], report['prior_period'])}'
                    ' · 同比 ${_delta(report['expense'], report['prior_year'])}',
                  ),
                ] else ...[
                  Muted(
                    '${balanceAccount.isEmpty ? '全部账户总余额' : model.account(balanceAccount)} · $grainLabel',
                  ),
                  _Lines(
                    labels: labels,
                    groups: [
                      [
                        for (final point in series)
                          if (balanceAccount.isEmpty)
                            number(
                              point['balance_total'] ??
                                  object(point['balances']).values.fold<int>(
                                    0,
                                    (sum, value) => sum + number(value),
                                  ),
                            )
                          else
                            number(object(point['balances'])[balanceAccount]),
                      ],
                    ],
                  ),
                ],
              ]),
            ),
            _CategoryPanel(model),
            Panel(
              title: '划分结构',
              icon: Icons.stacked_bar_chart_rounded,
              child: _Bars(
                series,
                [
                  ...model.divisions,
                  {'id': unassigned, 'name': '未划分', 'color': '#829087'},
                ],
                labels: labels,
                keyName: 'divisions',
                stacked: true,
              ),
            ),
            if (merchants.isNotEmpty)
              ExpansionTile(
                title: const Text('商户排行'),
                children: [
                  for (final merchant in merchants)
                    entry(
                      string(merchant[0]),
                      '',
                      actions: [Amount(money(merchant[1]))],
                    ),
                ],
              ),
          ], gap: 16),
          _HomeBudgets(model),
        ],
        minimum: 370,
        gap: 16,
      ),
    ], gap: 16);
  }

  String _delta(Object? actual, Object? base) {
    final before = number(base);
    return before > 0
        ? '${((number(actual) / before - 1) * 100).toStringAsFixed(1)}%'
        : '—';
  }
}

class _HomeBudgets extends StatelessWidget {
  const _HomeBudgets(this.model);
  final LedgerModel model;

  @override
  Widget build(BuildContext context) {
    final reports = records(model.report['budgets']);
    final budgetById = {
      for (final budget in model.budgets) budget['id']: budget,
    };
    return Panel(
      title: '预算管理',
      icon: Icons.savings_outlined,
      actions: [
        button(
          '全部预算',
          () => perform(context, () => model.go(LedgerPage.budgets)),
        ),
        button(
          '新建预算包',
          () => editBudget(context, model),
          icon: Icons.add,
          primary: true,
        ),
      ],
      child: reports.isEmpty
          ? const EmptyState('当前区间没有预算进度。')
          : stack([
              for (final (index, item) in reports.indexed) ...[
                if (index != 0) const Divider(height: 1),
                BudgetCard(
                  model,
                  item,
                  onEdit: budgetById[item['id']] == null
                      ? null
                      : () =>
                            editBudget(context, model, budgetById[item['id']]),
                ),
              ],
            ]),
    );
  }
}

String _axisLabel(Json point, String grain) {
  final label = string(point['label'] ?? point['month']);
  return grain == 'day' && label.length > 5 ? label.substring(5) : label;
}

Widget _legend(String name, Color color) => Row(
  mainAxisSize: MainAxisSize.min,
  children: [
    Container(
      width: 9,
      height: 9,
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(3),
      ),
    ),
    const SizedBox(width: 5),
    Muted(name),
  ],
);

class _Bars extends StatelessWidget {
  const _Bars(
    this.series,
    this.catalog, {
    required this.labels,
    required this.keyName,
    required this.stacked,
  });

  final List<Json> series;
  final List<Json> catalog;
  final List<String> labels;
  final String keyName;
  final bool stacked;

  @override
  Widget build(BuildContext context) {
    if (series.isEmpty) return const EmptyState('当前区间没有数据。');
    final colors = <String, Color>{
      for (var i = 0; i < catalog.length; i++)
        string(catalog[i]['id']): catalogColor(catalog[i]['color'], i),
    };
    final rows = [
      for (final item in series)
        stacked
            ? object(item[keyName])
                  .map((key, value) => MapEntry(key, number(value)))
            : {'': number(item['amount'])},
    ];
    final active = rows
        .expand((row) => row.entries)
        .where((entry) => entry.value != 0)
        .map((entry) => entry.key)
        .toSet();
    final ordered = [
      ...colors.keys.where(active.contains),
      ...active.where((key) => !colors.containsKey(key)),
    ];
    final names = {
      for (final item in catalog) string(item['id']): string(item['name']),
    };
    var positive = 0;
    var negative = 0;
    for (final row in rows) {
      positive = math.max(
        positive,
        row.values.where((v) => v > 0).fold(0, (a, b) => a + b),
      );
      negative = math.max(
        negative,
        row.values.where((v) => v < 0).fold(0, (a, b) => a - b),
      );
    }
    const height = 154.0;
    final scale = height / math.max(1, positive + negative);
    final positiveHeight = positive == 0 && negative == 0
        ? height
        : positive * scale;
    final negativeHeight = height - positiveHeight;
    final theme = Theme.of(context);

    return stack([
      LayoutBuilder(
        builder: (context, constraints) {
          const labelWidth = 61.0;
          final width = constraints.maxWidth;
          final slot = width / rows.length;
          final count = math.max(
            1,
            math.min(labels.length, (width / labelWidth).floor()),
          );
          final indexes = [
            for (var i = 0; i < count; i++)
              count == 1
                  ? labels.length ~/ 2
                  : (i * (labels.length - 1) / (count - 1)).round(),
          ];
          return Column(
            children: [
              SizedBox(
                height: height,
                child: Stack(
                  children: [
                    Positioned(
                      left: 0,
                      right: 0,
                      top: positiveHeight.clamp(0.0, height - 1),
                      child: Divider(
                        height: 1,
                        color: theme.colorScheme.outlineVariant,
                      ),
                    ),
                    Row(
                      children: [
                        for (var i = 0; i < rows.length; i++)
                          Expanded(
                            child: Tooltip(
                              message:
                                  '${series[i]['label'] ?? series[i]['month']} · ${money(series[i]['amount'])}'
                                  '${stacked ? ordered.where((key) => (rows[i][key] ?? 0) != 0).map((key) => '\n${names[key] ?? '未分类'} ${money(rows[i][key])}').join() : ''}',
                              child: SizedBox(
                                height: height,
                                child: Center(
                                  child: SizedBox(
                                    width: math.min(25, slot * .76),
                                    child: Column(
                                      children: [
                                        SizedBox(
                                          height: positiveHeight,
                                          child: ClipRect(
                                            child: Column(
                                              mainAxisAlignment:
                                                  MainAxisAlignment.end,
                                              children: [
                                                for (final key in ordered)
                                                  if ((rows[i][key] ?? 0) > 0)
                                                    _segment(
                                                      rows[i][key]! * scale,
                                                      colors[key] ??
                                                          chartPalette.first,
                                                    ),
                                              ],
                                            ),
                                          ),
                                        ),
                                        SizedBox(
                                          height: negativeHeight,
                                          child: ClipRect(
                                            child: Column(
                                              children: [
                                                for (final key in ordered)
                                                  if ((rows[i][key] ?? 0) < 0)
                                                    _segment(
                                                      -rows[i][key]! * scale,
                                                      colors[key] ??
                                                          chartPalette.first,
                                                    ),
                                              ],
                                            ),
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
              SizedBox(
                height: 24,
                child: Stack(
                  children: [
                    for (final index in indexes)
                      Positioned(
                        left: (slot * (index + .5) - labelWidth / 2).clamp(
                          0.0,
                          math.max(0.0, width - labelWidth),
                        ),
                        width: math.min(labelWidth, width),
                        top: 4,
                        child: Text(
                          labels[index],
                          textAlign: TextAlign.center,
                          style: theme.textTheme.labelSmall,
                          maxLines: 1,
                        ),
                      ),
                  ],
                ),
              ),
            ],
          );
        },
      ),
      if (stacked && ordered.isNotEmpty)
        Wrap(
          spacing: 11,
          runSpacing: 5,
          children: [
            for (final key in ordered)
              _legend(names[key] ?? '未分类', colors[key] ?? chartPalette.first),
          ],
        ),
    ], gap: 7);
  }

  Widget _segment(double height, Color color) => SizedBox(
    height: height,
    width: double.infinity,
    child: ColoredBox(color: color),
  );
}

class _CategoryPanel extends StatelessWidget {
  const _CategoryPanel(this.model);
  final LedgerModel model;

  @override
  Widget build(BuildContext context) {
    final drill = model.categoryDrill;
    final values = <String, int>{};
    for (final item in object(model.report['category_totals']).entries) {
      final category = model.category(item.key);
      if (drill.isNotEmpty &&
          category['id'] != drill &&
          category['parent_id'] != drill)
        continue;
      final id = drill.isEmpty
          ? category['parent_id'] ?? category['id']
          : category['id'];
      values.update(
        string(id),
        (old) => old + number(item.value),
        ifAbsent: () => number(item.value),
      );
    }
    final entries = values.entries.where((entry) => entry.value > 0).toList()
      ..sort((a, b) => b.value.compareTo(a.value));
    final total = entries.fold(0, (total, entry) => total + entry.value);
    return Panel(
      title: drill.isEmpty ? '分类占比' : '${model.category(drill)['name']} · 子类',
      icon: Icons.donut_large_outlined,
      actions: [
        if (drill.isNotEmpty)
          button('全部分类', () {
            model.categoryDrill = '';
            model.repaint();
          }),
      ],
      child: entries.isEmpty
          ? const EmptyState('当前区间没有可展示的净支出。')
          : stack([
              Center(
                child: SizedBox.square(
                  dimension: 142,
                  child: CustomPaint(
                    painter: _Donut(
                      entries.map((entry) => entry.value / total).toList(),
                    ),
                    child: Center(
                      child: Padding(
                        padding: const EdgeInsets.all(25),
                        child: FittedBox(child: Amount(money(total))),
                      ),
                    ),
                  ),
                ),
              ),
              for (var index = 0; index < entries.length; index++)
                InkWell(
                  onTap:
                      drill.isEmpty &&
                          model.categories.any(
                            (row) => row['parent_id'] == entries[index].key,
                          )
                      ? () {
                          model.categoryDrill = entries[index].key;
                          model.repaint();
                        }
                      : null,
                  child: entry(
                    model.categoryLabel(entries[index].key),
                    '${(entries[index].value / total * 100).toStringAsFixed(1)}%',
                    leading: Container(
                      width: 10,
                      height: 10,
                      decoration: BoxDecoration(
                        color: chartPalette[index % chartPalette.length],
                        borderRadius: BorderRadius.circular(3),
                      ),
                    ),
                    actions: [
                      Amount(money(entries[index].value), size: 14),
                      if (drill.isEmpty &&
                          model.categories.any(
                            (row) => row['parent_id'] == entries[index].key,
                          ))
                        const Icon(Icons.chevron_right, size: 16),
                    ],
                  ),
                ),
            ], gap: 3),
    );
  }
}

class _Donut extends CustomPainter {
  const _Donut(this.proportions);
  final List<double> proportions;

  @override
  void paint(Canvas canvas, Size size) {
    final bounds = (Offset.zero & size).deflate(12);
    var angle = -math.pi / 2;
    for (var i = 0; i < proportions.length; i++) {
      final sweep = math.pi * 2 * proportions[i];
      canvas.drawArc(
        bounds,
        angle,
        sweep,
        false,
        Paint()
          ..color = chartPalette[i % chartPalette.length]
          ..strokeWidth = 16
          ..style = PaintingStyle.stroke,
      );
      angle += sweep;
    }
  }

  @override
  bool shouldRepaint(_Donut oldDelegate) =>
      oldDelegate.proportions != proportions;
}

class _Lines extends StatelessWidget {
  const _Lines({required this.labels, required this.groups});
  final List<String> labels;
  final List<List<int>> groups;

  @override
  Widget build(BuildContext context) {
    if (labels.isEmpty || groups.isEmpty) return const EmptyState('当前没有数据。');
    final colors = Theme.of(context).colorScheme;
    return SizedBox(
      height: 168,
      width: double.infinity,
      child: CustomPaint(
        painter: _LinePainter(
          labels,
          groups,
          colors.outlineVariant,
          colors.onSurfaceVariant,
          Directionality.of(context),
        ),
      ),
    );
  }
}

class _LinePainter extends CustomPainter {
  _LinePainter(
    this.labels,
    this.groups,
    this.gridColor,
    this.textColor,
    this.direction,
  );

  final List<String> labels;
  final List<List<int>> groups;
  final Color gridColor;
  final Color textColor;
  final TextDirection direction;

  @override
  void paint(Canvas canvas, Size size) {
    final minimum = groups.expand((row) => row).fold(0, math.min);
    final maximum = groups.expand((row) => row).fold(1, math.max);
    final minLabel = yuan(minimum).split('.').first;
    final maxLabel = yuan(maximum).split('.').first;
    final inset = math.max(minLabel.length, maxLabel.length) * 7.0 + 8;
    final width = math.max(1.0, size.width - inset - 14);
    final height = size.height - 26;
    double x(int i) =>
        inset +
        (labels.length == 1 ? width / 2 : i / (labels.length - 1) * width);
    double y(num value) => 7 + (maximum - value) / (maximum - minimum) * height;
    final guide = Paint()
      ..color = gridColor
      ..strokeWidth = 1;

    for (var i = 0; i < 4; i++) {
      final value = minimum + (maximum - minimum) * i / 3;
      canvas.drawLine(
        Offset(inset, y(value)),
        Offset(size.width - 5, y(value)),
        guide,
      );
      final label = _text((value / 100).round().toString());
      label.paint(
        canvas,
        Offset(inset - label.width - 4, y(value) - label.height / 2),
      );
    }

    final steps = math.min(labels.length, size.width >= 360 ? 6 : 4);
    final indexes = <int>{
      for (var i = 0; i < steps; i++)
        steps == 1 ? 0 : (i * (labels.length - 1) / (steps - 1)).round(),
    };
    for (final index in indexes) {
      final label = _text(labels[index]);
      label.paint(
        canvas,
        Offset(
          (x(index) - label.width / 2)
              .clamp(0.0, math.max(0.0, size.width - label.width))
              .toDouble(),
          size.height - label.height,
        ),
      );
    }

    for (var i = 0; i < groups.length; i++) {
      final points = groups[i];
      if (points.isEmpty) continue;
      final color = chartPalette[i % chartPalette.length];
      final path = Path()..moveTo(x(0), y(points.first));
      for (var j = 1; j < points.length; j++) {
        path.lineTo(x(j), y(points[j]));
      }
      canvas.drawPath(
        path,
        Paint()
          ..color = color
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2,
      );
      if (points.length <= 12) {
        for (var j = 0; j < points.length; j++) {
          canvas.drawCircle(
            Offset(x(j), y(points[j])),
            2.3,
            Paint()..color = color,
          );
        }
      }
    }
  }

  TextPainter _text(String value) => TextPainter(
    text: TextSpan(
      text: value,
      style: TextStyle(color: textColor, fontSize: 10, fontFamily: 'Remi Sans'),
    ),
    textDirection: direction,
  )..layout();

  @override
  bool shouldRepaint(_LinePainter oldDelegate) =>
      oldDelegate.labels != labels ||
      oldDelegate.groups != groups ||
      oldDelegate.textColor != textColor;
}
