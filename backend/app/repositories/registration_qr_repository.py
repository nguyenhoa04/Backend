from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.models.registration_qr_token import RegistrationQrToken
from app.repositories.base import BaseRepository


class RegistrationQrRepository(BaseRepository[RegistrationQrToken]):
    model = RegistrationQrToken

    def get_by_token(self, token: str) -> RegistrationQrToken | None:
        stmt = (
            select(RegistrationQrToken)
            .options(joinedload(RegistrationQrToken.cabinet))
            .where(RegistrationQrToken.token == token)
        )
        return self.db.scalar(stmt)

    def increment_used_count(self, registration_qr_token: RegistrationQrToken) -> RegistrationQrToken:
        registration_qr_token.used_count = RegistrationQrToken.used_count + 1
        return self.update(registration_qr_token)
