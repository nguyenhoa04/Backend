class DemoSession {
  final String id;
  final String userId;
  final String cabinetId;
  final String cabinetCode;
  final String status;
  final DateTime startedAt;

  const DemoSession({
    required this.id,
    required this.userId,
    required this.cabinetId,
    required this.cabinetCode,
    required this.status,
    required this.startedAt,
  });
}
