import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/app/providers.dart';
import 'package:smart_vending_app/features/admin_products/data/models/admin_product_model.dart';
import 'package:smart_vending_app/features/admin_products/data/repositories/admin_product_repository.dart';
import 'package:smart_vending_app/features/admin_products/presentation/providers/admin_product_provider.dart';
import 'package:smart_vending_app/features/admin_products/presentation/screens/admin_product_list_screen.dart';
import 'package:smart_vending_app/features/admin_refill/data/models/cabinet_inventory_model.dart';
import 'package:smart_vending_app/features/auth/data/models/user_model.dart';
import 'package:smart_vending_app/features/debt/presentation/providers/debt_provider.dart';
import 'package:smart_vending_app/features/debt/presentation/widgets/debt_summary_card.dart';
import 'package:smart_vending_app/features/sessions/data/models/live_temp_cart_model.dart';

import 'helpers/debt_fakes.dart';
import 'home_screen_session_test.dart' as home;

final captured =
    jsonDecode(
          File('test/fixtures/local_catalog_prices.json').readAsStringSync(),
        )
        as Map<String, dynamic>;
final products = (captured['products']['items'] as List)
    .map((p) => AdminProductModel.fromJson(Map<String, dynamic>.from(p as Map)))
    .toList();
const expected = {
  'pepsi_can_330ml': 15000,
  'milo_180ml': 12000,
  'nabati_cheese_50g': 10000,
  'pocky_strawberry_38g': 30000,
  'th_true_milk_110ml': 12000,
};

class _Admin extends home.HomeAuth {
  @override
  UserModel get user =>
      UserModel.fromJson({...super.user.toJson(), 'role': 'admin'});
}

class _Products extends AdminProductRepository {
  _Products() : super(api: home.api());
  @override
  Future<AdminProductListResult> listProducts({
    String? search,
    bool? isActive,
    int offset = 0,
    int limit = 100,
  }) async => AdminProductListResult(items: products, total: products.length);
}

void main() {
  test(
    'Actual API capture preserves catalog/inventory IDs and canonical prices',
    () {
      expect({for (final p in products) p.sku: p.unitPrice}, expected);
      expect(products.map((p) => p.id).toSet(), hasLength(5));
      for (final raw in captured['inventories'] as List) {
        final inventory = CabinetInventoryModel.fromJson(
          Map<String, dynamic>.from(raw as Map),
        );
        expect({for (final p in inventory.items) p.sku: p.unitPrice}, expected);
      }
      final bySku = {for (final p in products) p.sku: p};
      final quantities = {
        'pepsi_can_330ml': 1,
        'pocky_strawberry_38g': 1,
        'nabati_cheese_50g': 2,
      };
      final lines = [
        for (final entry in quantities.entries)
          LiveTempCartItemModel(
            productId: bySku[entry.key]!.id,
            sku: entry.key,
            name: bySku[entry.key]!.name,
            quantity: entry.value,
            unitPrice: bySku[entry.key]!.unitPrice,
            unitWeightGrams: bySku[entry.key]!.unitWeightGrams,
          ),
      ];
      expect(lines.fold<double>(0, (sum, item) => sum + item.subtotal), 65000);
    },
  );

  for (final dark in [false, true]) {
    testWidgets('Product list renders API prices at 320px/1.5x dark=$dark', (
      tester,
    ) async {
      tester.view.physicalSize = const Size(320, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authProvider.overrideWith((ref) => _Admin()),
            adminProductProvider.overrideWith(
              (ref) => AdminProductProvider(repository: _Products()),
            ),
          ],
          child: MaterialApp(
            theme: ThemeData(
              brightness: dark ? Brightness.dark : Brightness.light,
            ),
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: const TextScaler.linear(1.5)),
              child: child!,
            ),
            home: const AdminProductListScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();
      for (final product in products) {
        final finder = find.text(product.sku);
        await tester.scrollUntilVisible(
          finder,
          250,
          scrollable: find.byType(Scrollable).last,
        );
        expect(finder, findsOneWidget);
        expect(
          find.textContaining(formatVnd(product.unitPrice.toInt())),
          findsWidgets,
        );
      }
      expect(tester.takeException(), isNull);
    });
  }

  for (final balance in [9999, 10000]) {
    testWidgets(
      'Wallet eligibility shows server minimum 10,000 at balance $balance',
      (tester) async {
        final repo = FakeDebtRepository()
          ..response = debtSummaryJson(
            debt: 0,
            wallet: balance,
            minimum: captured['minimum_balance'] as int,
            accepted: true,
          );
        final state = DebtProvider(repository: repo);
        await state.refresh();
        await tester.pumpWidget(
          ProviderScope(
            overrides: [debtProvider.overrideWith((ref) => state)],
            child: const MaterialApp(home: Scaffold(body: DebtSummaryCard())),
          ),
        );
        expect(find.text('Số dư tối thiểu: 10.000 đ'), findsOneWidget);
        expect(state.purchaseBlocked, balance < 10000);
        expect(
          find.text('Bạn đủ điều kiện mua hàng.'),
          balance == 10000 ? findsOneWidget : findsNothing,
        );
      },
    );
  }
}
