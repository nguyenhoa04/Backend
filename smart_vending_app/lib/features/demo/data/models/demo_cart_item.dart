import 'demo_product.dart';

class DemoCartItem {
  final DemoProduct product;
  final int quantity;

  const DemoCartItem({required this.product, required this.quantity});

  double get totalPrice => product.price * quantity;

  DemoCartItem copyWith({DemoProduct? product, int? quantity}) {
    return DemoCartItem(
      product: product ?? this.product,
      quantity: quantity ?? this.quantity,
    );
  }
}
