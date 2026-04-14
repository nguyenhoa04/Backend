import 'demo_cart_item.dart';

class DemoOrder {
  final String id;
  final String orderCode;
  final String sessionId;
  final String userId;
  final List<DemoCartItem> items;
  final double totalAmount;
  final String status;
  final String paymentStatus;
  final bool refunded;
  final DateTime createdAt;
  final DateTime updatedAt;

  const DemoOrder({
    required this.id,
    required this.orderCode,
    required this.sessionId,
    required this.userId,
    required this.items,
    required this.totalAmount,
    required this.status,
    required this.paymentStatus,
    required this.refunded,
    required this.createdAt,
    required this.updatedAt,
  });

  DemoOrder copyWith({
    String? id,
    String? orderCode,
    String? sessionId,
    String? userId,
    List<DemoCartItem>? items,
    double? totalAmount,
    String? status,
    String? paymentStatus,
    bool? refunded,
    DateTime? createdAt,
    DateTime? updatedAt,
  }) {
    return DemoOrder(
      id: id ?? this.id,
      orderCode: orderCode ?? this.orderCode,
      sessionId: sessionId ?? this.sessionId,
      userId: userId ?? this.userId,
      items: items ?? this.items,
      totalAmount: totalAmount ?? this.totalAmount,
      status: status ?? this.status,
      paymentStatus: paymentStatus ?? this.paymentStatus,
      refunded: refunded ?? this.refunded,
      createdAt: createdAt ?? this.createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }
}
