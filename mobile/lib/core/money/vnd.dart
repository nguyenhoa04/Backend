/// Parse existing Decimal/Numeric JSON without passing through floating point.
/// Fractional VND is rejected rather than rounded.
int? wholeVndOrNull(Object? value) {
  final match = RegExp(r'^([0-9]+)(?:\.0+)?$').firstMatch(value.toString());
  return match == null ? null : int.tryParse(match.group(1)!);
}
