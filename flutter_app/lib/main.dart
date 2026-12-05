import 'dart:async';
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import 'browser.dart';
import 'budget.dart';
import 'catalog.dart';
import 'imports.dart';
import 'ledger.dart';
import 'overview.dart';
import 'transactions.dart';
import 'ui.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const RemiApp());
}

const navigation = {
  LedgerPage.overview: ('总览', Icons.space_dashboard_outlined),
  LedgerPage.transactions: ('交易', Icons.receipt_long_outlined),
  LedgerPage.imports: ('导入账单', Icons.file_upload_outlined),
  LedgerPage.budgets: ('预算包', Icons.pie_chart_outline),
  LedgerPage.catalog: ('账本设置', Icons.tune),
};

class RemiApp extends StatefulWidget {
  const RemiApp({super.key});

  @override
  State<RemiApp> createState() => _RemiAppState();
}

class _RemiAppState extends State<RemiApp> {
  final navigator = GlobalKey<NavigatorState>();
  late final LedgerModel model = LedgerModel(BrowserApi());
  late ThemeMode mode = switch (readTheme()) {
    'dark' => ThemeMode.dark,
    'light' => ThemeMode.light,
    _ => ThemeMode.system,
  };
  bool fontsReady = false;
  bool hadSession = false;

  @override
  void initState() {
    super.initState();
    model.addListener(_sessionChanged);
    unawaited(model.initialize());
    unawaited(
      loadLocalFonts().whenComplete(() {
        if (mounted) setState(() => fontsReady = true);
      }),
    );
  }

  void _sessionChanged() {
    if (hadSession && model.data == null) {
      // Discard any open editor, date picker, and file preview on lock.
      navigator.currentState?.popUntil((route) => route.isFirst);
    }
    hadSession = model.data != null;
  }

  @override
  void dispose() {
    model.removeListener(_sessionChanged);
    model.dispose();
    super.dispose();
  }

  void toggleTheme(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    setState(() => mode = dark ? ThemeMode.light : ThemeMode.dark);
    writeTheme(dark ? 'light' : 'dark');
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    navigatorKey: navigator,
    title: '知余 Remi',
    debugShowCheckedModeBanner: false,
    locale: const Locale('zh', 'CN'),
    supportedLocales: const [Locale('zh', 'CN')],
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    themeMode: mode,
    theme: remiTheme(Brightness.light),
    darkTheme: remiTheme(Brightness.dark),
    home: ListenableBuilder(
      listenable: model,
      builder: (context, _) {
        if (!fontsReady)
          return const Scaffold(
            body: Center(child: CircularProgressIndicator()),
          );
        return model.data == null
            ? AuthScreen(model: model)
            : LedgerShell(
                model: model,
                toggleTheme: () => toggleTheme(context),
              );
      },
    ),
  );
}

class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key, required this.model});
  final LedgerModel model;

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  final user = TextEditingController();
  final password = TextEditingController();
  final form = GlobalKey<FormState>();
  String error = '';
  bool busy = false;

  Future<void> submit() async {
    if (busy || !form.currentState!.validate()) return;
    setState(() {
      busy = true;
      error = '';
    });
    try {
      await widget.model.unlock({
        'username': user.text,
        'password': password.text,
      });
    } catch (failure) {
      if (mounted) setState(() => error = failure.toString());
    } finally {
      if (mounted) {
        password.clear();
        setState(() => busy = false);
      }
    }
  }

  @override
  void dispose() {
    user.dispose();
    password.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final model = widget.model;
    final configured = model.configured == true;
    final title = configured ? '解锁账本' : '创建本地账本';
    final problem = error.isEmpty ? model.authMessage : error;
    return Scaffold(
      body: LayoutBuilder(
        builder: (context, limits) {
          final wide = limits.maxWidth >= 810;
          final card = Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(28),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 370),
                child: model.configured == null
                    ? stack([
                        const Brand(),
                        if (problem.isEmpty)
                          const Center(child: CircularProgressIndicator())
                        else ...[
                          Note(problem, warning: true),
                          button('重试', model.initialize),
                        ],
                      ], gap: 22)
                    : Form(
                        key: form,
                        child: AutofillGroup(
                          child: stack([
                            if (!wide)
                              const Align(
                                alignment: Alignment.centerLeft,
                                child: Brand(),
                              ),
                            PageTitle(
                              title,
                              description: configured
                                  ? '输入账号和账本口令，继续记账。'
                                  : '设置账号和口令，账本将加密保存在本机。',
                            ),
                            TextFormField(
                              controller: user,
                              autofocus: wide,
                              maxLength: 64,
                              autofillHints: const [AutofillHints.username],
                              decoration: const InputDecoration(
                                labelText: '账号',
                                prefixIcon: Icon(Icons.person_outline),
                                counterText: '',
                              ),
                              validator: (input) =>
                                  string(input).trim().isEmpty ? '请输入账号' : null,
                            ),
                            TextFormField(
                              controller: password,
                              obscureText: true,
                              maxLength: 128,
                              autofillHints: [
                                configured
                                    ? AutofillHints.password
                                    : AutofillHints.newPassword,
                              ],
                              decoration: const InputDecoration(
                                labelText: '账本口令',
                                prefixIcon: Icon(Icons.lock_outline),
                                counterText: '',
                              ),
                              validator: (input) =>
                                  string(input).length < (configured ? 1 : 8)
                                  ? (configured ? '请输入账本口令' : '账本口令至少 8 位')
                                  : null,
                              onFieldSubmitted: (_) => submit(),
                            ),
                            if (problem.isNotEmpty)
                              Note(problem, warning: error.isNotEmpty),
                            button(
                              busy ? '正在打开…' : title,
                              busy ? null : submit,
                              primary: true,
                            ),
                          ], gap: 16),
                        ),
                      ),
              ),
            ),
          );
          if (!wide) return card;
          return Row(
            children: [
              Expanded(
                child: ColoredBox(
                  color: forest,
                  child: Stack(
                    fit: StackFit.expand,
                    children: [
                      const ExcludeSemantics(
                        child: CustomPaint(painter: _LedgerArt()),
                      ),
                      const Positioned(
                        left: 45,
                        top: 42,
                        child: Brand(inverse: true),
                      ),
                      Positioned(
                        left: 48,
                        bottom: 56,
                        right: 30,
                        child: Text(
                          '个人账本',
                          style: Theme.of(context).textTheme.headlineLarge!
                              .copyWith(color: const Color(0xfff3f0dc)),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              Expanded(child: card),
            ],
          );
        },
      ),
    );
  }
}

class _LedgerArt extends CustomPainter {
  const _LedgerArt();

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width * .55, size.height * .48);
    final radius = math.min(size.width, size.height) * .38;
    final stroke = Paint()
      ..color = leaf.withValues(alpha: .28)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1;
    final gridPaint = Paint()
      ..color = leaf.withValues(alpha: .12)
      ..strokeWidth = 1;
    for (var index = -4; index <= 4; index++) {
      final distance = index * radius / 4;
      canvas.drawLine(
        center.translate(-radius, distance),
        center.translate(radius, distance),
        gridPaint,
      );
      canvas.drawLine(
        center.translate(distance, -radius),
        center.translate(distance, radius),
        gridPaint,
      );
    }
    for (final scale in [.43, .71, 1.0]) {
      canvas.drawCircle(center, radius * scale, stroke);
    }
    final point = center.translate(radius * .71, -radius * .71);
    canvas.drawCircle(point, radius * .04, Paint()..color = ochre);
    final path = Path()
      ..moveTo(center.dx - radius, center.dy + radius * .47)
      ..cubicTo(
        center.dx - radius * .56,
        center.dy + radius * .47,
        center.dx + radius * .28,
        center.dy - radius * .43,
        point.dx,
        point.dy,
      );
    canvas.drawPath(
      path,
      Paint()
        ..color = leaf
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2,
    );
  }

  @override
  bool shouldRepaint(_LedgerArt oldDelegate) => false;
}

class LedgerShell extends StatelessWidget {
  const LedgerShell({
    super.key,
    required this.model,
    required this.toggleTheme,
  });
  final LedgerModel model;
  final VoidCallback toggleTheme;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final wide = constraints.maxWidth >= 920;
      final owner = string(model.data?['owner']);
      final dark = Theme.of(context).brightness == Brightness.dark;
      final topActions = [
        IconButton(
          tooltip: dark ? '切换浅色模式' : '切换深色模式',
          onPressed: toggleTheme,
          icon: Icon(
            dark ? Icons.light_mode_outlined : Icons.dark_mode_outlined,
          ),
        ),
        if (!wide)
          IconButton(
            tooltip: '锁定账本',
            onPressed: model.lock,
            icon: const Icon(Icons.lock_outline),
          ),
        Tooltip(
          message: owner,
          child: CircleAvatar(
            radius: 15,
            backgroundColor: Theme.of(context)
                .colorScheme
                .surfaceContainerHighest,
            child: Text(
              owner.isEmpty
                  ? 'R'
                  : String.fromCharCode(owner.runes.first).toUpperCase(),
            ),
          ),
        ),
      ];
      final screen = Scaffold(
        appBar: AppBar(
          toolbarHeight: 61,
          bottom: model.loading && model.loadedPage == model.page
              ? const PreferredSize(
                  preferredSize: Size.fromHeight(2),
                  child: LinearProgressIndicator(minHeight: 2),
                )
              : null,
          title: wide
              ? Text(
                  navigation[model.page]!.$1,
                  style: Theme.of(context).textTheme.titleMedium,
                )
              : const Brand(),
          actions: [...topActions, const SizedBox(width: 16)],
        ),
        body: SafeArea(
          top: false,
          child: model.loading && model.loadedPage != model.page
              ? const Center(child: CircularProgressIndicator())
              : model.loadError.isNotEmpty && model.loadedPage != model.page
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Note(model.loadError, warning: true),
                        const SizedBox(height: 12),
                        button('重试', model.load),
                      ],
                    ),
                  ),
                )
              : SingleChildScrollView(
                  key: PageStorageKey(model.page),
                  padding: EdgeInsets.fromLTRB(
                    wide ? 28 : 14,
                    18,
                    wide ? 28 : 14,
                    30,
                  ),
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 1320),
                      child: stack([
                        if (model.loadError.isNotEmpty) ...[
                          Note(model.loadError, warning: true),
                          Align(
                            alignment: Alignment.centerLeft,
                            child: button('重试', model.load),
                          ),
                        ],
                        switch (model.page) {
                          LedgerPage.overview => LedgerOverview(model),
                          LedgerPage.transactions => TransactionPage(model),
                          LedgerPage.imports => ImportPage(model),
                          LedgerPage.budgets => BudgetPage(model),
                          LedgerPage.catalog => CatalogPage(model),
                        },
                      ]),
                    ),
                  ),
                ),
        ),
        bottomNavigationBar: wide
            ? null
            : NavigationBar(
                selectedIndex: model.page.index,
                onDestinationSelected: (index) =>
                    model.go(LedgerPage.values[index]),
                destinations: [
                  for (final item in navigation.entries)
                    NavigationDestination(
                      icon: navIcon(item.key, item.value.$2),
                      label: item.value.$1,
                    ),
                ],
              ),
      );
      return !wide
          ? screen
          : Row(
              children: [
                SizedBox(
                  width: 214,
                  child: _Sidebar(model: model, icon: navIcon),
                ),
                Expanded(child: screen),
              ],
            );
    },
  );

  Widget navIcon(LedgerPage page, IconData icon) {
    final count = number(model.data?['pending']);
    return page == LedgerPage.imports && count > 0
        ? Badge(label: Text('$count'), child: Icon(icon))
        : Icon(icon);
  }
}

class _Sidebar extends StatelessWidget {
  const _Sidebar({required this.model, required this.icon});
  final LedgerModel model;
  final Widget Function(LedgerPage, IconData) icon;

  @override
  Widget build(BuildContext context) => Material(
    color: forest,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(15, 29, 15, 17),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: 11),
            child: Brand(inverse: true),
          ),
          const SizedBox(height: 34),
          for (final item in navigation.entries)
            Padding(
              padding: const EdgeInsets.only(bottom: 5),
              child: ListTile(
                contentPadding: const EdgeInsets.symmetric(horizontal: 12),
                title: Text(item.value.$1),
                leading: icon(item.key, item.value.$2),
                minLeadingWidth: 23,
                selected: model.page == item.key,
                textColor: const Color(0xffd8e6db),
                iconColor: const Color(0xffcadcd0),
                selectedColor: const Color(0xfff4f4ea),
                selectedTileColor: const Color(0xff325245),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(10),
                ),
                onTap: () => model.go(item.key),
              ),
            ),
          const Spacer(),
          const Divider(color: Color(0xff526e5e)),
          const ListTile(
            dense: true,
            minLeadingWidth: 22,
            leading: Icon(Icons.circle, size: 8, color: leaf),
            title: Text('本地账本', style: TextStyle(color: Color(0xffc9dccd))),
          ),
          TextButton.icon(
            onPressed: model.lock,
            icon: const Icon(Icons.lock_outline, size: 18),
            style: TextButton.styleFrom(
              foregroundColor: const Color(0xffd8e6db),
              alignment: Alignment.centerLeft,
            ),
            label: const Text('锁定账本'),
          ),
        ],
      ),
    ),
  );
}
