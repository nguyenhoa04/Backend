import 'order_item_model.dart';

/// Order model — the main order entity with line items.
class OrderModel {
  final String id;
  final String orderCode;
  final String? sessionId;
  final String userId;
  final String? walletId;
  final String status; // draft | confirmed | completed | cancelled
  final String paymentStatus; // unpaid | paid | failed | refunded
  final double subtotalAmount;
  final double discountAmount;
  final double finalAmount;
  final double refundedAmount;
  final String currency;
  final String? note;
  final List<OrderItemModel> items;
  final DateTime createdAt;
  final DateTime updatedAt;

  const OrderModel({
    required this.id,
    required this.orderCode,
    this.sessionId,
    required this.userId,
    this.walletId,
    required this.status,
    required this.paymentStatus,
    required this.subtotalAmount,
    required this.discountAmount,
    required this.finalAmount,
    required this.refundedAmount,
    required this.currency,
    this.note,
    required this.items,
    required this.createdAt,
    required this.updatedAt,
  });

  factory OrderModel.fromJson(Map<String, dynamic> json) {
    return OrderModel(
      id: json['id'] as String,
      orderCode: json['order_code'] as String,
      sessionId: json['session_id'] as String?,
      userId: json['user_id'] as String,
      walletId: json['wallet_id'] as String?,
      status: json['status'] as String,
      paymentStatus: json['payment_status'] as String,
      subtotalAmount: double.parse(json['subtotal_amount'].toString()),
      discountAmount: double.parse(json['discount_amount'].toString()),
      finalAmount: double.parse(json['final_amount'].toString()),
      refundedAmount: double.parse(json['refunded_amount'].toString()),
      currency: json['currency'] as String,
      note: json['note'] as String?,
      items: (json['items'] as List<dynamic>? ?? [])
          .map((e) => OrderItemModel.fromJson(e as Map<String, dynamic>))
          .toList(),
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }
}
