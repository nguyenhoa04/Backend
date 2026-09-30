from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.registration_qr_token import RegistrationQrToken


class RegistrationQrRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, registration_qr_token: RegistrationQrToken) -> RegistrationQrToken:
        self.db.add(registration_qr_token)
        self.db.flush()
        self.db.refresh(registration_qr_token)
        return registration_qr_token

    def get_by_token(self, token: str) -> RegistrationQrToken | None:
        stmt = (
            select(RegistrationQrToken)
            .options(joinedload(RegistrationQrToken.cabinet))
            .where(RegistrationQrToken.token == token)
        )
        return self.db.scalar(stmt)

    def update(self, registration_qr_token: RegistrationQrToken) -> RegistrationQrToken:
        self.db.add(registration_qr_token)
        self.db.flush()
        self.db.refresh(registration_qr_token)
        return registration_qr_token

    def increment_used_count(self, registration_qr_token: RegistrationQrToken) -> RegistrationQrToken:
        registration_qr_token.used_count += 1
        return self.update(registration_qr_token)

