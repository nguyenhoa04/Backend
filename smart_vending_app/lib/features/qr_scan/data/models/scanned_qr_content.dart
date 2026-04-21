/// The type of QR code recognized by the Smart Vending system.
enum QrType {
  /// QR for opening / accessing a cabinet (existing user).
  cabinetAccess,

  /// QR for beginning account registration (new user).
  register,

  /// Anything the parser could not classify.
  unknown,
}

/// Parsed content from a scanned QR code.
class ScannedQrContent {
  /// Classified QR type.
  final QrType type;

  /// The verbatim string encoded in the QR code.
  final String rawValue;

  /// Parsed URI when the QR payload is encoded as a URL or deep link.
  final Uri? sourceUri;

  /// Cabinet identifier for cabinet access QR values.
  final String? cabinetCode;

  /// Optional backend-issued access token carried by the cabinet QR.
  final String? accessToken;

  /// Invite code for registration QR values.
  final String? inviteCode;

  /// Optional backend-issued registration token.
  final String? registrationToken;

  /// Optional cabinet reference included in registration QR values.
  final String? cabinetRef;

  /// Unmapped fields that may still be useful later.
  final Map<String, String> metadata;

  /// A user-friendly error message when parsing fails.
  final String? errorMessage;

  const ScannedQrContent({
    required this.type,
    required this.rawValue,
    this.sourceUri,
    this.cabinetCode,
    this.accessToken,
    this.inviteCode,
    this.registrationToken,
    this.cabinetRef,
    this.metadata = const {},
    this.errorMessage,
  });

  bool get isValid => type != QrType.unknown && errorMessage == null;
  bool get isCabinetAccess => type == QrType.cabinetAccess;
  bool get isRegister => type == QrType.register;

  String get typeLabel {
    switch (type) {
      case QrType.cabinetAccess:
        return 'Cabinet Access';
      case QrType.register:
        return 'Registration';
      case QrType.unknown:
        return 'Unknown';
    }
  }

  @override
  String toString() {
    return 'ScannedQrContent(type=$type, cabinetCode=$cabinetCode, '
        'inviteCode=$inviteCode, registrationToken=$registrationToken, '
        'error=$errorMessage)';
  }
}
