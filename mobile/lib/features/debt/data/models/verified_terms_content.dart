import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'debt_models.dart';

/// The hash and displayed text always come from the same unmodified byte buffer.
class VerifiedTermsContent {
  final String identity;
  final String text;
  final String calculatedHash;
  const VerifiedTermsContent._(this.identity, this.text, this.calculatedHash);

  factory VerifiedTermsContent.verify(
    PurchaseTerms terms,
    List<int> responseBytes,
  ) {
    final bytes = Uint8List.fromList(responseBytes);
    if (!terms.isApproved ||
        bytes.isEmpty ||
        bytes.length > 1048576 ||
        bytes.contains(0) ||
        bytes.contains(13) ||
        (bytes.length >= 3 &&
            bytes[0] == 239 &&
            bytes[1] == 187 &&
            bytes[2] == 191)) {
      throw const FormatException('Unapproved terms or invalid UTF-8 profile.');
    }
    final text = utf8.decode(bytes, allowMalformed: false);
    if (!listEquals(utf8.encode(text), bytes)) {
      throw const FormatException('Terms encoding changed.');
    }
    final digest = sha256.convert(bytes).toString();
    if (digest != terms.documentSha256) {
      throw const FormatException(
        'Terms content does not match the approved hash.',
      );
    }
    return VerifiedTermsContent._(terms.identity, text, digest);
  }
}
