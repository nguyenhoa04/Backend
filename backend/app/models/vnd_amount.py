from sqlalchemy import BigInteger
from sqlalchemy.types import TypeDecorator


class VndAmount(TypeDecorator):
    """Whole VND for new debt records; never truncate floats or Decimals.

    Existing wallet Numeric/Decimal columns deliberately remain unchanged.
    A future service must validate integrality before converting wallet money.
    Database checks additionally reject fractional raw SQLite inserts.
    """

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and (type(value) is not int or not -(2**63) <= value < 2**63):
            raise ValueError("VND debt amounts must be signed 64-bit integers.")
        return value
