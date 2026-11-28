import 'dart:convert';

import '../data/models/scanned_qr_content.dart';

/// Parses raw QR values into a typed [ScannedQrContent].
///
/// Recommended project format:
/// `smartvending://qr?type=cabinet_access&cabinet_code=CAB-01`
/// `smartvending://qr?type=register&invite_code=INV-2026`
///
/// The parser also accepts:
/// * `https://...` URLs with equivalent query parameters
/// * JSON payloads with a `type` field
/// * raw query strings like `type=register&invite_code=INV-2026`
class QrParser {
  QrParser._();

  static ScannedQrContent parse(String rawValue) {
    final trimmed = rawValue.trim();
    if (trimmed.isEmpty) {
      return _invalid(rawValue, 'Mã QR không có nội dung.');
    }

    final uriParsed = _tryParseUri(trimmed);
    if (uriParsed != null) return uriParsed;

    final jsonParsed = _tryParseJson(trimmed);
    if (jsonParsed != null) return jsonParsed;

    final queryParsed = _tryParseQueryString(trimmed);
    if (queryParsed != null) return queryParsed;

    return _invalid(
      rawValue,
      'Định dạng mã QR không được hỗ trợ. Vui lòng quét mã của Smart Vending.',
    );
  }

  static ScannedQrContent? _tryParseUri(String rawValue) {
    final uri = Uri.tryParse(rawValue);
    if (uri == null) return null;

    final hasSupportedScheme = switch (uri.scheme.toLowerCase()) {
      'smartvending' || 'https' || 'http' => true,
      _ => false,
    };
    if (!hasSupportedScheme || uri.queryParameters.isEmpty) {
      return null;
    }

    final payload = <String, dynamic>{...uri.queryParameters};
    if (!payload.containsKey('type') && uri.pathSegments.isNotEmpty) {
      payload['type'] = uri.pathSegments.last;
    }

    return _parsePayload(rawValue: rawValue, payload: payload, sourceUri: uri);
  }

  static ScannedQrContent? _tryParseJson(String rawValue) {
    try {
      final decoded = jsonDecode(rawValue);
      if (decoded is! Map<String, dynamic>) {
        return null;
      }
      return _parsePayload(rawValue: rawValue, payload: decoded);
    } catch (_) {
      return null;
    }
  }

  static ScannedQrContent? _tryParseQueryString(String rawValue) {
    if (!rawValue.contains('=') || rawValue.contains('{')) {
      return null;
    }

    try {
      final decoded = Uri.splitQueryString(rawValue);
      return _parsePayload(rawValue: rawValue, payload: decoded);
    } catch (_) {
      return null;
    }
  }

  static ScannedQrContent _parsePayload({
    required String rawValue,
    required Map<String, dynamic> payload,
    Uri? sourceUri,
  }) {
    final normalized = <String, String>{};

    for (final entry in payload.entries) {
      final key = entry.key.trim().toLowerCase();
      final value = entry.value?.toString().trim();
      if (key.isNotEmpty && value != null && value.isNotEmpty) {
        normalized[key] = value;
      }
    }

    final type = _normalizeType(normalized['type'] ?? normalized['qr_type']);
    if (type == null) {
      return _invalid(
        rawValue,
        'Loại mã QR không được hỗ trợ. Vui lòng quét mã mở tủ hoặc đăng ký.',
        sourceUri: sourceUri,
      );
    }

    switch (type) {
      case QrType.cabinetAccess:
        return _parseCabinetAccess(rawValue, normalized, sourceUri);
      case QrType.register:
        return _parseRegister(rawValue, normalized, sourceUri);
      case QrType.unknown:
        return _invalid(
          rawValue,
          'Loại mã QR không được hỗ trợ.',
          sourceUri: sourceUri,
        );
    }
  }

  static QrType? _normalizeType(String? value) {
    if (value == null || value.isEmpty) return null;

    switch (value.toLowerCase()) {
      case 'cabinet_access':
      case 'cabinet-access':
      case 'cabinet':
      case 'access':
        return QrType.cabinetAccess;
      case 'register':
      case 'registration':
      case 'signup':
      case 'sign_up':
        return QrType.register;
      default:
        return null;
    }
  }

  static ScannedQrContent _parseCabinetAccess(
    String rawValue,
    Map<String, String> payload,
    Uri? sourceUri,
  ) {
    final cabinetCode = _readFirst(payload, const [
      'cabinet_code',
      'cabinet_ref',
    ]);
    if (cabinetCode == null) {
      return _invalid(
        rawValue,
        'Mã QR mở tủ thiếu mã định danh tủ.',
        sourceUri: sourceUri,
      );
    }

    return ScannedQrContent(
      type: QrType.cabinetAccess,
      rawValue: rawValue,
      sourceUri: sourceUri,
      cabinetCode: cabinetCode,
      accessToken: _readFirst(payload, const ['access_token', 'token']),
      metadata: _metadata(payload, const [
        'type',
        'qr_type',
        'cabinet_code',
        'cabinet_ref',
        'access_token',
        'token',
      ]),
    );
  }

  static ScannedQrContent _parseRegister(
    String rawValue,
    Map<String, String> payload,
    Uri? sourceUri,
  ) {
    final inviteCode = _readFirst(payload, const [
      'invite_code',
      'invite',
      'referral_code',
    ]);
    final registrationToken = _readFirst(payload, const [
      'registration_token',
      'register_token',
      'token',
    ]);
    final cabinetRef = _readFirst(payload, const [
      'cabinet_ref',
      'cabinet_code',
    ]);

    if (inviteCode == null && registrationToken == null && cabinetRef == null) {
      return _invalid(
        rawValue,
        'Mã QR đăng ký thiếu mã mời hoặc thông tin tủ.',
        sourceUri: sourceUri,
      );
    }

    return ScannedQrContent(
      type: QrType.register,
      rawValue: rawValue,
      sourceUri: sourceUri,
      inviteCode: inviteCode,
      registrationToken: registrationToken,
      cabinetRef: cabinetRef,
      metadata: _metadata(payload, const [
        'type',
        'qr_type',
        'invite_code',
        'invite',
        'referral_code',
        'registration_token',
        'register_token',
        'token',
        'cabinet_ref',
        'cabinet_code',
      ]),
    );
  }

  static String? _readFirst(Map<String, String> payload, List<String> keys) {
    for (final key in keys) {
      final value = payload[key];
      if (value != null && value.isNotEmpty) {
        return value;
      }
    }
    return null;
  }

  static Map<String, String> _metadata(
    Map<String, String> payload,
    List<String> knownKeys,
  ) {
    final metadata = Map<String, String>.from(payload);
    for (final key in knownKeys) {
      metadata.remove(key);
    }
    return Map.unmodifiable(metadata);
  }

  static ScannedQrContent _invalid(
    String rawValue,
    String message, {
    Uri? sourceUri,
  }) {
    return ScannedQrContent(
      type: QrType.unknown,
      rawValue: rawValue,
      sourceUri: sourceUri,
      errorMessage: message,
    );
  }
}
