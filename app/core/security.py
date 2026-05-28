import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Any

from passlib.context import CryptContext

from app.core.config import settings


secret_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")


def hash_secret(secret: str) -> str:
    return secret_context.hash(secret)


def verify_secret(secret: str, hashed_secret: str) -> bool:
    return secret_context.verify(secret, hashed_secret)


def create_password_hash(password: str) -> str:
    return hash_secret(password)


def verify_password(password: str, password_hash: str) -> bool:
    return verify_secret(password, password_hash)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_refresh_token() -> str:
    return token_urlsafe(48)


def _base64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _base64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_access_token(
    subject: str,
    *,
    expires_delta: timedelta | None = None,
    additional_claims: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    expires_at = now + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    payload: dict[str, Any] = {
        "sub": subject,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    if additional_claims:
        payload.update(additional_claims)

    header = {"alg": settings.ALGORITHM, "typ": "JWT"}
    if settings.ALGORITHM != "HS256":
        raise ValueError("Only HS256 is supported by the built-in JWT signer.")

    signing_input = ".".join(
        [
            _base64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8")),
            _base64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
        ]
    )
    signature = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{signing_input}.{_base64url_encode(signature)}"


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        encoded_header, encoded_payload, encoded_signature = token.split(".")
        signing_input = f"{encoded_header}.{encoded_payload}"
        expected_signature = hmac.new(
            settings.SECRET_KEY.encode("utf-8"),
            signing_input.encode("ascii"),
            hashlib.sha256,
        ).digest()
        signature = _base64url_decode(encoded_signature)
        if not hmac.compare_digest(signature, expected_signature):
            raise ValueError("Invalid token signature.")

        header = json.loads(_base64url_decode(encoded_header))
        if header.get("alg") != settings.ALGORITHM:
            raise ValueError("Invalid token algorithm.")

        payload = json.loads(_base64url_decode(encoded_payload))
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid access token.") from exc

    expires_at = payload.get("exp")
    if not isinstance(expires_at, int):
        raise ValueError("Access token is missing an expiration.")
    if datetime.now(timezone.utc).timestamp() >= expires_at:
        raise ValueError("Access token has expired.")
    if payload.get("type") != "access":
        raise ValueError("Invalid token type.")
    return payload
