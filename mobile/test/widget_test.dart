import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:smart_vending_app/app/app.dart';

void main() {
  testWidgets(
    'App renders Vietnamese splash and controls on an English device',
    (tester) async {
      tester.binding.platformDispatcher.localeTestValue = const Locale(
        'en',
        'US',
      );
      addTearDown(tester.binding.platformDispatcher.clearLocaleTestValue);
      await tester.pumpWidget(const ProviderScope(child: SmartVendingApp()));
      await tester.pump();
      expect(find.text('Smart Vending'), findsOneWidget);
      final context = tester.element(find.text('Smart Vending'));
      expect(Localizations.localeOf(context), const Locale('vi', 'VN'));
      expect(MaterialLocalizations.of(context).cancelButtonLabel, 'Huỷ');
      expect(MaterialLocalizations.of(context).backButtonTooltip, 'Quay lại');
    },
  );
}
