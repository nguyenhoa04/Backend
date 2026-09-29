from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.models.qr_access_token import QrAccessToken, QrAccessTokenStatus
from app.repositories.base import BaseRepository


class QrAccessRepository(BaseRepository[QrAccessToken]):
    model = QrAccessToken

    def get_by_token(self, token: str) -> QrAccessToken | None:
        stmt = (
            select(QrAccessToken)
            .options(joinedload(QrAccessToken.cabinet))
            .where(QrAccessToken.token == token)
        )
        return self.db.scalar(stmt)

    def get_active_token_for_user_and_cabinet(self, user_id: UUID, cabinet_id: UUID) -> QrAccessToken | None:
        stmt = (
            select(QrAccessToken)
            .options(joinedload(QrAccessToken.cabinet))
            .where(
                QrAccessToken.user_id == user_id,
                QrAccessToken.cabinet_id == cabinet_id,
                QrAccessToken.status == QrAccessTokenStatus.VALID,
            )
            .order_by(QrAccessToken.created_at.desc())
        )
        return self.db.scalar(stmt)
