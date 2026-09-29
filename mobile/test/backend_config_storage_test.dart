import 'package:flutter_test/flutter_test.dart';
import 'package:smart_vending_app/core/storage/backend_config_storage.dart';

void main() {
  group('BackendConfigStorage.normalizeBaseUrl', () {
    test('adds a default http scheme', () {
      expect(
        BackendConfigStorage.normalizeBaseUrl('192.168.1.108:8000'),
        'http://192.168.1.108:8000',
      );
    });

    test('strips a trailing slash', () {
      expect(
        BackendConfigStorage.normalizeBaseUrl('http://192.168.1.108:8000/'),
        'http://192.168.1.108:8000',
      );
    });

    test('rejects invalid input', () {
      expect(BackendConfigStorage.normalizeBaseUrl(''), isNull);
      expect(
        BackendConfigStorage.normalizeBaseUrl('ftp://example.com'),
        isNull,
      );
      expect(BackendConfigStorage.normalizeBaseUrl('http:///'), isNull);
    });
  });
}
