import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'ledger.dart';
import 'selection.dart';

const forest = Color(0xff173b30);
const leaf = Color(0xffa9c38b);
const ochre = Color(0xffc59755);
const ink = Color(0xff202b24);

const chartPalette = [
  Color(0xff4e8062),
  Color(0xff99b47d),
  Color(0xffc49755),
  Color(0xff6d929e),
  Color(0xffaa7771),
  Color(0xff8581a5),
  Color(0xff9d8064),
  Color(0xff7a9375),
  Color(0xffae8766),
  Color(0xff538997),
  Color(0xff997c96),
  Color(0xff5d84aa),
];

Color catalogColor(Object? value, [int index = 0]) {
  final hex = string(value);
  if (RegExp(r'^#[0-9a-fA-F]{6}$').hasMatch(hex)) {
    return Color(0xff000000 | int.parse(hex.substring(1), radix: 16));
  }
  return chartPalette[index % chartPalette.length];
}

Color? divisionTint(BuildContext context, LedgerModel model, Object? division) {
  final color = model.divisionColor(division);
  if (color == null) return null;
  final dark = Theme.of(context).brightness == Brightness.dark;
  return catalogColor(color).withValues(alpha: dark ? .22 : .12);
}

class DivisionLabel extends StatelessWidget {
  const DivisionLabel(this.model, this.division, {super.key});

  final LedgerModel model;
  final Object? division;

  @override
  Widget build(BuildContext context) {
    final color = model.divisionColor(division);
    final label = model.division(division);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (color != null) ...[
          Icon(Icons.circle, size: 8, color: catalogColor(color)),
          const SizedBox(width: 6),
        ],
        Flexible(
          child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis),
        ),
      ],
    );
  }
}

class TransactionDirection extends StatelessWidget {
  const TransactionDirection(
    this.direction, {
    super.key,
    this.excluded = false,
  });

  final Object? direction;
  final bool excluded;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final (icon, tone) = switch ((excluded, direction)) {
      (true, _) => (Icons.remove_circle_outline, colors.onSurfaceVariant),
      (_, 'income') => (Icons.south_west_rounded, colors.primary),
      (_, 'expense') => (
        Icons.north_east_rounded,
        theme.brightness == Brightness.dark
            ? const Color(0xffefac8a)
            : const Color(0xff9b4d2f),
      ),
      (_, 'transfer') => (Icons.swap_horiz_rounded, colors.onSurfaceVariant),
      _ => (Icons.remove_rounded, colors.onSurfaceVariant),
    };
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 16, color: tone),
        const SizedBox(width: 4),
        Text(excluded ? '不计收支' : directions[direction] ?? '—'),
      ],
    );
  }
}

ThemeData remiTheme(Brightness brightness) {
  final dark = brightness == Brightness.dark;
  final printed = ColorScheme.fromSeed(
    seedColor: forest,
    brightness: brightness,
  );
  final colors = printed.copyWith(
    primary: dark ? const Color(0xffb6d59d) : const Color(0xff32634d),
    onPrimary: dark ? const Color(0xff192c1f) : Colors.white,
    surface: dark ? const Color(0xff1c2b24) : const Color(0xfffdfcf8),
    onSurface: dark ? const Color(0xffe5eee4) : ink,
    onSurfaceVariant: dark ? const Color(0xffb1c3b5) : const Color(0xff56635a),
    surfaceContainerLow: dark
        ? const Color(0xff22332a)
        : const Color(0xfff3f0e7),
    surfaceContainerHighest: dark
        ? const Color(0xff2c4034)
        : const Color(0xffeeeee5),
    outlineVariant: dark ? const Color(0xff384d40) : const Color(0xffe2e5d9),
  );
  final base = ThemeData(
    brightness: brightness,
    colorScheme: colors,
    scaffoldBackgroundColor: dark
        ? const Color(0xff14211b)
        : const Color(0xfff6f4ee),
    fontFamily: 'Remi Sans',
    fontFamilyFallback: const ['Remi Emoji'],
    useMaterial3: true,
    visualDensity: VisualDensity.standard,
  );
  return base.copyWith(
    textTheme: base.textTheme.copyWith(
      headlineLarge: base.textTheme.headlineLarge!.copyWith(
        fontSize: 34,
        fontWeight: FontWeight.w700,
        height: 1.15,
      ),
      titleLarge: base.textTheme.titleLarge!.copyWith(
        fontSize: 19,
        fontWeight: FontWeight.w700,
      ),
      titleMedium: base.textTheme.titleMedium!.copyWith(
        fontWeight: FontWeight.w700,
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: colors.surface,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: BorderSide(color: colors.outlineVariant),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(0, 42),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(0, 40),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        side: BorderSide(color: colors.outlineVariant),
      ),
    ),
  );
}

class RemiMark extends StatelessWidget {
  const RemiMark({super.key, this.size = 40, this.inverse = false});

  final double size;
  final bool inverse;

  @override
  Widget build(BuildContext context) => Container(
    width: size,
    height: size,
    decoration: BoxDecoration(
      color: inverse ? leaf : forest,
      borderRadius: BorderRadius.circular(size * .29),
    ),
    child: CustomPaint(painter: _MarkPainter(inverse ? forest : leaf)),
  );
}

class _MarkPainter extends CustomPainter {
  const _MarkPainter(this.color);
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final unit = size.width / 40;
    canvas.save();
    canvas.scale(unit);
    final stroke = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.8
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    canvas.drawPath(
      Path()
        ..moveTo(12, 29)
        ..lineTo(12, 11)
        ..lineTo(21, 11)
        ..cubicTo(30, 11, 30, 22, 21, 22)
        ..lineTo(12, 22),
      stroke,
    );
    canvas.drawPath(
      Path()
        ..moveTo(20, 22)
        ..lineTo(28, 29),
      stroke,
    );
    canvas.drawCircle(const Offset(31, 14), 1.35, Paint()..color = color);
    canvas.restore();
  }

  @override
  bool shouldRepaint(_MarkPainter oldDelegate) => oldDelegate.color != color;
}

class Brand extends StatelessWidget {
  const Brand({super.key, this.inverse = false});
  final bool inverse;

  @override
  Widget build(BuildContext context) {
    final foreground = inverse
        ? const Color(0xfff1f1df)
        : Theme.of(context).colorScheme.onSurface;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        RemiMark(inverse: inverse),
        const SizedBox(width: 11),
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '知余',
              style: TextStyle(
                color: foreground,
                fontWeight: FontWeight.w700,
                fontSize: 20,
                height: 1.1,
              ),
            ),
            Text(
              'Remi',
              style: TextStyle(
                color: foreground.withValues(alpha: .70),
                letterSpacing: 1.8,
                fontSize: 12,
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class Panel extends StatelessWidget {
  const Panel({
    super.key,
    required this.title,
    required this.child,
    this.actions = const [],
    this.icon,
  });

  final String title;
  final Widget child;
  final List<Widget> actions;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        border: Border.all(color: theme.colorScheme.outlineVariant),
        borderRadius: BorderRadius.circular(16),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: 12,
            runSpacing: 9,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (icon != null) ...[
                    Icon(icon, size: 19, color: theme.colorScheme.primary),
                    const SizedBox(width: 8),
                  ],
                  Text(title, style: theme.textTheme.titleLarge),
                ],
              ),
              ...actions,
            ],
          ),
          const SizedBox(height: 14),
          child,
        ],
      ),
    );
  }
}

class PageTitle extends StatelessWidget {
  const PageTitle(
    this.title, {
    super.key,
    this.description,
    this.actions = const [],
  });

  final String title;
  final String? description;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) => Wrap(
    alignment: WrapAlignment.spaceBetween,
    crossAxisAlignment: WrapCrossAlignment.center,
    runSpacing: 14,
    spacing: 24,
    children: [
      Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: Theme.of(context).textTheme.headlineLarge),
          if (description != null) ...[
            const SizedBox(height: 7),
            Muted(description!),
          ],
        ],
      ),
      if (actions.isNotEmpty)
        Wrap(spacing: 8, runSpacing: 8, children: actions),
    ],
  );
}

class Muted extends StatelessWidget {
  const Muted(this.text, {super.key});
  final String text;

  @override
  Widget build(BuildContext context) => Text(
    text,
    style: TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant),
  );
}

class Amount extends StatelessWidget {
  const Amount(this.text, {super.key, this.size = 16, this.color});
  final String text;
  final double size;
  final Color? color;

  @override
  Widget build(BuildContext context) => Text(
    text,
    style: TextStyle(
      fontSize: size,
      fontWeight: FontWeight.w700,
      fontFeatures: const [FontFeature.tabularFigures()],
      color: color,
    ),
  );
}

class SummaryMetrics extends StatelessWidget {
  const SummaryMetrics(this.model, {super.key, this.emphasis = true});
  final LedgerModel model;
  final bool emphasis;

  @override
  Widget build(BuildContext context) {
    final report = model.report;
    final budgets = records(report['budgets'])
        .where((item) => item['period'] == 'month')
        .toList();
    return grid(
      [
        _Metric(
          '净支出',
          money(report['expense']),
          modes[model.mode]!,
          Icons.arrow_upward_rounded,
          emphasis,
        ),
        _Metric(
          '收入',
          money(report['income']),
          '',
          Icons.arrow_downward_rounded,
          false,
        ),
        _Metric(
          '自付净额',
          money(report['self_paid']),
          '扣除退款与报销',
          Icons.account_balance_wallet_outlined,
          false,
        ),
        _Metric(
          '月度预算包剩余',
          budgets.isEmpty
              ? '—'
              : money(
                  budgets.fold<int>(
                    0,
                    (total, budget) => total + number(budget['remaining']),
                  ),
                ),
          '',
          Icons.savings_outlined,
          false,
        ),
      ],
      minimum: 175,
      count: 4,
      gap: 12,
    );
  }
}

class OverviewMetrics extends StatelessWidget {
  const OverviewMetrics(
    this.model, {
    super.key,
    required this.balanceAccount,
    required this.onBalanceAccount,
  });

  final LedgerModel model;
  final String balanceAccount;
  final ValueChanged<String> onBalanceAccount;

  @override
  Widget build(BuildContext context) {
    final balance = model.accounts.fold<int>(
      0,
      (total, row) =>
          total +
          (balanceAccount.isEmpty || row['id'] == balanceAccount
              ? number(row['balance'])
              : 0),
    );
    return grid(
      [
        _Metric(
          '总收入',
          money(model.report['income']),
          '',
          Icons.arrow_downward_rounded,
          true,
          height: 160,
        ),
        _Metric(
          '总支出',
          money(model.report['expense']),
          '${modes[model.mode]}净额',
          Icons.arrow_upward_rounded,
          false,
          height: 160,
        ),
        _Metric(
          balanceAccount.isEmpty ? '总余额' : '账户余额',
          money(balance),
          '',
          Icons.account_balance_wallet_outlined,
          false,
          height: 160,
          footer: SearchableChoices(
            label: '余额账户',
            options: {'': '全部账户', ...model.options(model.accounts)},
            selected: {balanceAccount},
            onSelect: onBalanceAccount,
          ),
        ),
      ],
      minimum: 200,
      count: 3,
      gap: 12,
    );
  }
}

class _Metric extends StatelessWidget {
  const _Metric(
    this.label,
    this.amount,
    this.detail,
    this.icon,
    this.highlight, {
    this.height = 146,
    this.footer,
  });
  final String label;
  final String amount;
  final String detail;
  final IconData icon;
  final bool highlight;
  final double height;
  final Widget? footer;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final foreground = highlight ? const Color(0xfff3f3e6) : colors.onSurface;
    final secondary = highlight
        ? const Color(0xffc8dbca)
        : colors.onSurfaceVariant;
    return Container(
      height: height,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: highlight ? forest : colors.surface,
        border: Border.all(color: highlight ? forest : colors.outlineVariant),
        borderRadius: BorderRadius.circular(15),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(label, style: TextStyle(color: secondary)),
              ),
              const SizedBox(width: 5),
              Icon(icon, color: highlight ? leaf : colors.primary, size: 19),
            ],
          ),
          const SizedBox(height: 13),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Amount(amount, size: 30, color: foreground),
          ),
          if (detail.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(detail, style: TextStyle(fontSize: 12, color: secondary)),
          ],
          if (footer != null) ...[const Spacer(), footer!],
        ],
      ),
    );
  }
}

class Note extends StatelessWidget {
  const Note(this.text, {super.key, this.warning = false});
  final String text;
  final bool warning;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: warning ? colors.errorContainer : colors.surfaceContainerLow,
        borderRadius: BorderRadius.circular(9),
      ),
      child: Text(
        text,
        style: TextStyle(
          color: warning ? colors.onErrorContainer : colors.onSurfaceVariant,
        ),
      ),
    );
  }
}

class EmptyState extends StatelessWidget {
  const EmptyState(this.title, {super.key, this.action});
  final String title;
  final Widget? action;

  @override
  Widget build(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.symmetric(vertical: 23),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            Icons.inbox_outlined,
            color: Theme.of(context).colorScheme.primary,
            size: 25,
          ),
          const SizedBox(height: 8),
          Muted(title),
          if (action != null) ...[const SizedBox(height: 12), action!],
        ],
      ),
    ),
  );
}

Widget stack(List<Widget> items, {double gap = 12}) => Column(
  crossAxisAlignment: CrossAxisAlignment.stretch,
  children: [
    for (var i = 0; i < items.length; i++) ...[
      if (i > 0) SizedBox(height: gap),
      items[i],
    ],
  ],
);

Widget grid(
  List<Widget> items, {
  double minimum = 365,
  int count = 2,
  double gap = 14,
}) => LayoutBuilder(
  builder: (context, constraints) {
    final columns = ((constraints.maxWidth + gap) / (minimum + gap))
        .floor()
        .clamp(1, count);
    final width = (constraints.maxWidth - (columns - 1) * gap) / columns;
    return Wrap(
      spacing: gap,
      runSpacing: gap,
      children: [for (final item in items) SizedBox(width: width, child: item)],
    );
  },
);

Widget button(
  String label,
  VoidCallback? onPressed, {
  IconData? icon,
  bool primary = false,
}) {
  if (primary) {
    return icon == null
        ? FilledButton(onPressed: onPressed, child: Text(label))
        : FilledButton.icon(
            onPressed: onPressed,
            icon: Icon(icon, size: 18),
            label: Text(label),
          );
  }
  return icon == null
      ? OutlinedButton(onPressed: onPressed, child: Text(label))
      : OutlinedButton.icon(
          onPressed: onPressed,
          icon: Icon(icon, size: 18),
          label: Text(label),
        );
}

Widget choices(
  Map<String, String> options,
  String current,
  ValueChanged<String> change,
) => Wrap(
  spacing: 5,
  runSpacing: 4,
  children: [
    for (final option in options.entries)
      ChoiceChip(
        showCheckmark: false,
        selected: current == option.key,
        label: Text(option.value),
        onSelected: (_) {
          if (option.key != current) change(option.key);
        },
      ),
  ],
);

Widget ledgerTable(
  List<String> headings,
  List<List<Widget>> cells, {
  bool raw = false,
  Color? Function(int index)? rowTint,
}) => SingleChildScrollView(
  scrollDirection: Axis.horizontal,
  child: DataTable(
    columnSpacing: 20,
    headingRowHeight: 42,
    dataRowMinHeight: 46,
    dataRowMaxHeight: raw ? double.infinity : 78,
    columns: [for (final title in headings) DataColumn(label: Text(title))],
    rows: [
      for (var i = 0; i < cells.length; i++)
        DataRow(
          color: rowTint == null ? null : WidgetStatePropertyAll(rowTint(i)),
          cells: [for (final cell in cells[i]) DataCell(cell)],
        ),
    ],
  ),
);

Widget entry(
  String title,
  String description, {
  List<Widget> actions = const [],
  Widget? leading,
}) => Padding(
  padding: const EdgeInsets.symmetric(vertical: 7),
  child: Row(
    children: [
      if (leading != null) ...[leading, const SizedBox(width: 12)],
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
            if (description.isNotEmpty) Muted(description),
          ],
        ),
      ),
      if (actions.isNotEmpty) ...[
        const SizedBox(width: 10),
        Flexible(
          child: Wrap(
            alignment: WrapAlignment.end,
            spacing: 5,
            runSpacing: 5,
            children: actions,
          ),
        ),
      ],
    ],
  ),
);

void message(BuildContext context, String value) {
  if (!context.mounted) return;
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(value)));
}

Future<void> perform(
  BuildContext context,
  Future<void> Function() action,
) async {
  try {
    await action();
  } catch (error) {
    message(context, error.toString());
  }
}

Future<void> mutate(
  BuildContext context,
  LedgerModel model,
  String path,
  String method, [
  Object? body,
  String success = '已保存',
]) async {
  await model.api.call(path, method: method, body: body);
  try {
    await model.refresh();
    message(
      context,
      model.loadError.isEmpty ? success : '$success。页面刷新失败，${model.loadError}',
    );
  } catch (error) {
    if (model.data != null) message(context, '$success。页面刷新失败，$error');
  }
}

Future<void> showInfo(BuildContext context, String title, Widget content) =>
    showLedgerForm(context, title, body: (_) => content);

Future<void> confirm(
  BuildContext context,
  String title,
  String description,
  Future<void> Function() submit, {
  bool warning = false,
}) => showLedgerForm(
  context,
  title,
  body: (_) => Note(description, warning: warning),
  submit: (_) => submit(),
  submitLabel: '确认',
);

Future<void> showLedgerForm(
  BuildContext context,
  String title, {
  Json initial = const {},
  required Widget Function(Fields) body,
  Future<void> Function(Json)? submit,
  String submitLabel = '保存',
  double width = 670,
}) async {
  await showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (_) =>
        _LedgerDialog(title, initial, body, submit, submitLabel, width),
  );
}

class _LedgerDialog extends StatefulWidget {
  const _LedgerDialog(
    this.title,
    this.initial,
    this.body,
    this.submit,
    this.submitLabel,
    this.width,
  );
  final String title;
  final Json initial;
  final Widget Function(Fields) body;
  final Future<void> Function(Json)? submit;
  final String submitLabel;
  final double width;

  @override
  State<_LedgerDialog> createState() => _LedgerDialogState();
}

class _LedgerDialogState extends State<_LedgerDialog> {
  final form = GlobalKey<FormState>();
  late final Json values = {...widget.initial};
  bool busy = false;
  String error = '';

  Future<void> submit() async {
    if (busy || !form.currentState!.validate()) return;
    setState(() {
      busy = true;
      error = '';
    });
    try {
      await widget.submit!(values);
      if (mounted && ModalRoute.of(context)?.isCurrent == true)
        Navigator.of(context).pop();
    } catch (failure) {
      if (mounted) setState(() => error = failure.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    constraints: BoxConstraints(maxWidth: widget.width),
    insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 22),
    title: Text(widget.title),
    content: SizedBox(
      width: widget.width,
      child: SingleChildScrollView(
        child: Form(
          key: form,
          child: IgnorePointer(
            ignoring: busy,
            child: stack([
              widget.body(
                Fields(context, values, (change) {
                  if (mounted) setState(change);
                }),
              ),
              if (error.isNotEmpty) Note(error, warning: true),
            ]),
          ),
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: busy ? null : () => Navigator.of(context).pop(),
        child: Text(widget.submit == null ? '关闭' : '取消'),
      ),
      if (widget.submit != null)
        button(
          busy ? '处理中…' : widget.submitLabel,
          busy ? null : submit,
          primary: true,
        ),
    ],
  );
}

class Fields {
  Fields(this.context, this.values, this.update);
  final BuildContext context;
  final Json values;
  final void Function(VoidCallback) update;
  String value(String name) => string(values[name]);

  void set(String name, Object? value) => update(() => values[name] = value);

  Widget text(
    String name,
    String label, {
    bool required = false,
    bool secret = false,
    bool readOnly = false,
    bool numeric = false,
    bool autofocus = false,
    int? max,
    int? min,
    int lines = 1,
    String? hint,
    int revision = 0,
    String? autofill,
    ValueChanged<String>? changed,
    VoidCallback? focusLost,
  }) {
    final field = TextFormField(
      key: ValueKey('text:$name:$revision'),
      initialValue: value(name),
      readOnly: readOnly,
      autofocus: autofocus,
      obscureText: secret,
      autofillHints: secret ? [autofill ?? AutofillHints.password] : null,
      maxLines: lines,
      maxLength: max,
      keyboardType: numeric
          ? const TextInputType.numberWithOptions(decimal: true, signed: true)
          : null,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        counterText: '',
      ),
      validator: (input) {
        final text = input ?? '';
        if (required && text.trim().isEmpty) return '请输入$label';
        if (min != null && text.length < min) return '${label}至少 $min 位';
        return null;
      },
      onChanged: (input) {
        values[name] = input;
        changed?.call(input);
      },
    );
    return focusLost == null
        ? field
        : Focus(
            onFocusChange: (focused) {
              if (!focused) focusLost();
            },
            child: field,
          );
  }

  Widget select(
    String name,
    String label,
    Map<String, String> options, {
    String? blank,
    bool required = false,
    bool enabled = true,
    ValueChanged<String>? changed,
  }) {
    final list = {if (blank != null) '': blank, ...options};
    final current = list.containsKey(value(name)) ? value(name) : null;
    return FormField<String>(
      key: ValueKey('select:$name:$current'),
      initialValue: current,
      enabled: enabled,
      validator: (input) =>
          required && (input == null || input.isEmpty) ? '请选择$label' : null,
      builder: (field) => SearchableChoices(
        label: label,
        options: list,
        selected: {if (field.value != null) field.value!},
        errorText: field.errorText,
        onSelect: enabled
            ? (input) {
                field.didChange(input);
                set(name, input);
                changed?.call(input);
              }
            : null,
      ),
    );
  }

  Widget check(String name, String label, {bool enabled = true}) =>
      CheckboxListTile(
        contentPadding: EdgeInsets.zero,
        controlAffinity: ListTileControlAffinity.leading,
        title: Text(label),
        value: flag(values[name]),
        onChanged: enabled ? (checked) => set(name, checked ?? false) : null,
      );

  Widget multi(String name, String label, Map<String, String> options) {
    final selected = array(values[name]).whereType<String>().toSet();
    return SearchableChoices(
      key: ValueKey('multiple:$name'),
      label: label,
      options: options,
      selected: selected,
      multiple: true,
      onSelect: (key) {
        final next = {...selected};
        if (!next.remove(key)) next.add(key);
        set(name, next.toList());
      },
    );
  }

  Widget date(
    String name,
    String label, {
    bool time = false,
    bool required = false,
    bool readOnly = false,
  }) {
    final shown = value(name).replaceFirst('T', ' ');
    return TextFormField(
      key: ValueKey('date:$name:$shown'),
      initialValue: shown,
      readOnly: readOnly,
      decoration: InputDecoration(
        labelText: label,
        hintText: time ? 'YYYY-MM-DD HH:mm:ss' : 'YYYY-MM-DD',
        suffixIcon: readOnly
            ? null
            : IconButton(
                tooltip: '选择$label',
                icon: const Icon(Icons.calendar_today_outlined, size: 19),
                onPressed: () async {
                  final fallback = DateTime.tryParse(nowLocal())!;
                  final current = DateTime.tryParse(value(name)) ?? fallback;
                  final chosen = await showDatePicker(
                    context: context,
                    initialDate: current.year >= 1900 && current.year <= 2200
                        ? current
                        : fallback,
                    firstDate: DateTime(1900),
                    lastDate: DateTime(2200, 12, 31),
                  );
                  if (chosen == null || !context.mounted) return;
                  if (!time) {
                    set(name, dateIso(chosen));
                    return;
                  }
                  final clock = await showTimePicker(
                    context: context,
                    initialTime: TimeOfDay.fromDateTime(current),
                  );
                  if (clock == null || !context.mounted) return;
                  final combined = DateTime(
                    chosen.year,
                    chosen.month,
                    chosen.day,
                    clock.hour,
                    clock.minute,
                    current.second,
                  );
                  set(name, combined.toIso8601String().substring(0, 19));
                },
              ),
      ),
      onChanged: (input) => values[name] = input.trim().replaceFirst(' ', 'T'),
      validator: (input) {
        final text = input?.trim() ?? '';
        if (text.isEmpty) return required ? '请输入$label' : null;
        final parsed = DateTime.tryParse(text);
        if (parsed == null ||
            text.length < 10 ||
            dateIso(parsed) != text.substring(0, 10) ||
            (!time && text.length != 10) ||
            (time && text.length < 16)) {
          return '请输入有效的$label';
        }
        return null;
      },
    );
  }
}

Widget filterBar(
  BuildContext context,
  LedgerModel model, {
  bool includeDay = true,
}) {
  const keys = [
    'account_id',
    'category_id',
    'division',
    'direction',
    'status',
    'min_amount',
    'max_amount',
    'merchant',
    'keyword',
  ];
  final active = keys
      .where((key) => (model.filters[key] ?? '').isNotEmpty)
      .length;
  Future<void> changeRange() async {
    final range = array(model.report['range']);
    await showLedgerForm(
      context,
      '自定义区间',
      initial: {
        'start': model.filters['start'] ?? range.firstOrNull ?? model.anchor,
        'end': model.filters['end'] ?? range.lastOrNull ?? model.anchor,
      },
      body: (f) => grid([
        f.date('start', '开始日期', required: true),
        f.date('end', '结束日期', required: true),
      ], minimum: 210),
      submitLabel: '应用日期',
      submit: (values) async {
        if (string(values['start']).compareTo(string(values['end'])) > 0) {
          throw const LedgerError('结束日期须晚于或等于开始日期');
        }
        await model.applyFilters({
          'view': 'custom',
          'start': string(values['start']),
          'end': string(values['end']),
          'anchor': string(values['end']),
        });
      },
    );
  }

  Future<void> filter() => showLedgerForm(
    context,
    '筛选交易',
    initial: {for (final key in keys) key: model.filters[key]},
    body: (f) => stack([
      grid([
        f.select(
          'account_id',
          '账户',
          model.options(model.accounts),
          blank: '全部账户',
        ),
        f.select('category_id', '分类', model.categoryOptions(), blank: '全部分类'),
        f.select('division', '划分', {
          ...model.options(model.divisions),
          unassigned: '未划分',
        }, blank: '全部划分'),
        f.select('direction', '方向', directions, blank: '全部方向'),
        f.select('status', '状态', statuses, blank: '全部状态'),
        f.text('min_amount', '最低金额', numeric: true),
        f.text('max_amount', '最高金额', numeric: true),
        f.text('merchant', '商户'),
        f.text('keyword', '关键字'),
      ], minimum: 230),
      if (active > 0)
        Align(
          alignment: Alignment.centerLeft,
          child: button('重置筛选', () {
            Navigator.of(f.context).pop();
            unawaited(
              perform(
                context,
                () => model.applyFilters({for (final key in keys) key: ''}),
              ),
            );
          }),
        ),
    ]),
    submitLabel: '应用筛选',
    submit: (values) async {
      final amounts = [
        for (final key in ['min_amount', 'max_amount'])
          string(values[key]).trim(),
      ];
      final input = RegExp(r'^(?:\d{1,10}(?:\.\d{0,2})?|\.\d{1,2})$');
      if (amounts.any((value) => value.isNotEmpty && !input.hasMatch(value))) {
        throw const LedgerError('请输入有效的筛选金额，最多保留两位小数');
      }
      await model.applyFilters({
        for (final key in keys) key: string(values[key]),
        'min_amount': amounts.first,
        'max_amount': amounts.last,
      });
    },
  );

  return Panel(
    title: '统计区间',
    child: Wrap(
      spacing: 18,
      runSpacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        choices(
          includeDay
              ? periods
              : const {'year': '年', 'month': '月', 'week': '周', 'custom': '自定义'},
          model.view,
          (value) {
            if (value == 'custom') {
              unawaited(changeRange());
              return;
            }
            unawaited(
              perform(context, () => model.applyFilters({'view': value})),
            );
          },
        ),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (model.view != 'custom')
              IconButton(
                tooltip: '上一区间',
                icon: const Icon(Icons.chevron_left),
                onPressed: () {
                  unawaited(
                    perform(
                      context,
                      () => model.applyFilters({
                        'anchor': shiftDate(model.anchor, model.view, -1),
                      }),
                    ),
                  );
                },
              ),
            if (model.view == 'custom')
              TextButton(onPressed: changeRange, child: Text(model.range))
            else
              Text(model.range),
            if (model.view != 'custom')
              IconButton(
                tooltip: '下一区间',
                icon: const Icon(Icons.chevron_right),
                onPressed: () {
                  unawaited(
                    perform(
                      context,
                      () => model.applyFilters({
                        'anchor': shiftDate(model.anchor, model.view, 1),
                      }),
                    ),
                  );
                },
              ),
          ],
        ),
        choices(modes, model.mode, (mode) {
          unawaited(perform(context, () => model.applyFilters({'mode': mode})));
        }),
        button(active == 0 ? '筛选' : '筛选 · $active', filter, icon: Icons.tune),
      ],
    ),
  );
}
