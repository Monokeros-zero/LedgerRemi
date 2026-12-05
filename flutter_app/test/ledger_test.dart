import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:remi/browser.dart';
import 'package:remi/ledger.dart';
import 'package:remi/main.dart';

void main() {
  test('formats signed cent amounts and shifts natural periods', () {
    expect(money(123456), '¥1,234.56');
    expect(money(-1001), '−¥10.01');
    expect(shiftDate('2024-03-31', 'month', -1), '2024-02-01');
    expect(shiftDate('2024-01-01', 'week', -1), '2023-12-25');
    expect(priorYear('2024-02-29'), '2023-02-28');
  });

  testWidgets('presents the original account and passphrase entry', (
    tester,
  ) async {
    final model = LedgerModel(BrowserApi())..configured = true;
    addTearDown(model.dispose);
    await tester.pumpWidget(
      MaterialApp(
        locale: const Locale('zh', 'CN'),
        supportedLocales: const [Locale('zh', 'CN')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: AuthScreen(model: model),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byType(TextFormField), findsNWidgets(2));
    expect(find.text('账本口令'), findsOneWidget);
    expect(find.text('解锁账本'), findsNWidgets(2));

    await tester.tap(find.widgetWithText(FilledButton, '解锁账本'));
    await tester.pumpAndSettle();
    expect(find.text('请输入账号'), findsOneWidget);
    expect(find.text('请输入账本口令'), findsOneWidget);
  });
}
