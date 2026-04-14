import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:smart_vending_app/app/app.dart';

void main() {
  testWidgets('App renders splash screen', (WidgetTester tester) async {
    await tester.pumpWidget(
      const ProviderScope(child: SmartVendingApp()),
    );

    // The splash screen shows the app name.
    expect(find.text('Smart Vending'), findsOneWidget);
  });
}
