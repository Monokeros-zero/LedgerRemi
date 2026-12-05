import 'package:flutter/gestures.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:remi/selection.dart';

void main() {
  testWidgets('filters options and scrolls through a long dropdown', (
    tester,
  ) async {
    String? selected;
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: Scaffold(
          body: Center(
            child: SizedBox(
              width: 240,
              child: SearchableChoices(
                label: '分类',
                options: {
                  for (var i = 1; i <= 40; i++) '$i': '分类 $i',
                  'laptop': '数码 / 笔记本电脑',
                },
                selected: const {},
                onSelect: (value) => selected = value,
              ),
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.byType(SearchableChoices));
    await tester.pumpAndSettle();
    final list = find.byType(ListView);
    final scrollable = tester.state<ScrollableState>(
      find.descendant(of: list, matching: find.byType(Scrollable)),
    );
    await tester.sendEventToBinding(
      PointerScrollEvent(
        kind: PointerDeviceKind.mouse,
        position: tester.getCenter(list),
        scrollDelta: const Offset(0, 660),
      ),
    );
    await tester.pumpAndSettle();
    expect(scrollable.position.pixels, greaterThan(0));

    await tester.enterText(find.byType(TextField), '  笔记本  ');
    await tester.pumpAndSettle();
    expect(scrollable.position.pixels, 0);
    expect(find.widgetWithText(MenuItemButton, '分类 1'), findsNothing);
    await tester.tap(find.widgetWithText(MenuItemButton, '数码 / 笔记本电脑'));
    await tester.pumpAndSettle();
    expect(selected, 'laptop');
    expect(find.byType(TextField), findsNothing);
  });

  testWidgets(
    'keeps multi-select open and preserves selections across searches',
    (tester) async {
      final selected = <String>{};
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: InkRipple.splashFactory),
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 240,
                child: StatefulBuilder(
                  builder: (context, update) => SearchableChoices(
                    label: '归集账户',
                    options: const {'wx': '微信零钱', 'cash': '现金'},
                    selected: selected,
                    multiple: true,
                    onSelect: (value) => update(() => selected.add(value)),
                  ),
                ),
              ),
            ),
          ),
        ),
      );

      await tester.tap(find.byType(SearchableChoices));
      await tester.pumpAndSettle();
      final search = find.byType(TextField);
      await tester.enterText(search, '微信');
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(MenuItemButton, '微信零钱'));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.check_box), findsOneWidget);

      await tester.enterText(search, '现');
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(MenuItemButton, '现金'));
      await tester.pumpAndSettle();
      expect(selected, {'wx', 'cash'});
      expect(search, findsOneWidget);
    },
  );
}
