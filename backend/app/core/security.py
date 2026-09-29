from passlib.context import CryptContext


secret_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")


def hash_secret(secret: str) -> str:
    return secret_context.hash(secret)


def verify_secret(secret: str, hashed_secret: str) -> bool:
    return secret_context.verify(secret, hashed_secret)
