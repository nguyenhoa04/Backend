import 'package:smart_vending_app/core/network/api_client.dart';

class AdminSession {
  const AdminSession(this.data);
  final Map<String, dynamic> data;
  String get id => data['id'] as String;
  String get code => data['session_code'] as String;
  String get status => data['status'] as String;
  Map<String, dynamic>? get reset => data['reset'] as Map<String, dynamic>?;
  List<String> get financialRecords =>
      (data['financial_records'] as List? ?? []).cast<String>();
  bool get pending => reset?['state'] == 'RESET_PENDING';
  bool get resetComplete => reset?['state'] == 'COMPLETED';
  bool get canHardDelete =>
      data['hard_delete_enabled'] == true && resetComplete;
}

class AdminSessionPage {
  const AdminSessionPage(this.items, this.total);
  final List<AdminSession> items;
  final int total;
}

class AdminSessionRepository {
  AdminSessionRepository({required ApiClient api}) : _api = api;
  final ApiClient _api;
  static const path = '/admin/sessions';

  Future<AdminSessionPage> list({int offset = 0}) async {
    final data =
        (await _api.get(
              path,
              queryParameters: {'offset': offset, 'limit': 30},
            )).data
            as Map<String, dynamic>;
    return AdminSessionPage(
      (data['items'] as List)
          .map((row) => AdminSession(Map<String, dynamic>.from(row)))
          .toList(),
      data['total'] as int,
    );
  }

  Future<Map<String, dynamic>> reset(
    String id,
    Map<String, dynamic> confirmation,
  ) async => Map<String, dynamic>.from(
    (await _api.post('$path/$id/reset', data: confirmation)).data,
  );

  Future<AdminSession> get(String id) async => AdminSession(
    Map<String, dynamic>.from((await _api.get('$path/$id')).data),
  );

  Future<void> hardDelete(String id, Map<String, dynamic> confirmation) async {
    await _api.post(
      '$path/$id/hard-delete',
      data: {...confirmation, 'confirm_hard_delete': true},
    );
  }
}
