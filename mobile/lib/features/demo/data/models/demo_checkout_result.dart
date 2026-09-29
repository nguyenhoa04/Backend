import 'demo_cart_item.dart';
import 'demo_order.dart';
import 'demo_session.dart';

class DemoCheckoutResult {
  final DemoSession session;
  final List<DemoCartItem> chargedItems;
  final DemoOrder order;
  final double walletBalanceAfterPayment;

  const DemoCheckoutResult({
    required this.session,
    required this.chargedItems,
    required this.order,
    required this.walletBalanceAfterPayment,
  });
}
