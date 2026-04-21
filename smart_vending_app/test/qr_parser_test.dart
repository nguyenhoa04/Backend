import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/features/qr_scan/data/models/scanned_qr_content.dart';
import 'package:smart_vending_app/features/qr_scan/utils/qr_parser.dart';

void main() {
  group('QrParser', () {
    test('parses cabinet access deep link format', () {
      final result = QrParser.parse(
        'smartvending://qr?type=cabinet_access&cabinet_code=CAB-SES-001',
      );

      expect(result.isValid, isTrue);
      expect(result.type, QrType.cabinetAccess);
      expect(result.cabinetCode, 'CAB-SES-001');
    });

    test('parses registration deep link format', () {
      final result = QrParser.parse(
        'smartvending://qr?type=register&invite_code=INV-2026&cabinet_ref=CAB-REG-001',
      );

      expect(result.isValid, isTrue);
      expect(result.type, QrType.register);
      expect(result.inviteCode, 'INV-2026');
      expect(result.cabinetRef, 'CAB-REG-001');
    });

    test('rejects malformed QR values', () {
      final result = QrParser.parse('hello world');

      expect(result.isValid, isFalse);
      expect(result.type, QrType.unknown);
      expect(result.errorMessage, isNotNull);
    });
  });
}
