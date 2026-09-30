from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.session_cart_snapshot import SessionCartSnapshot


class SessionCartSnapshotRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, snapshot: SessionCartSnapshot) -> SessionCartSnapshot:
        self.db.add(snapshot)
        self.db.flush()
        self.db.refresh(snapshot)
        return snapshot

    def list_by_session_id(
        self,
        session_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[SessionCartSnapshot]:
        stmt = (
            select(SessionCartSnapshot)
            .where(SessionCartSnapshot.session_id == session_id)
            .order_by(SessionCartSnapshot.created_at.desc(), SessionCartSnapshot.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())

    def get_latest_by_session_id(self, session_id: UUID) -> SessionCartSnapshot | None:
        stmt = (
            select(SessionCartSnapshot)
            .where(SessionCartSnapshot.session_id == session_id)
            .order_by(SessionCartSnapshot.created_at.desc(), SessionCartSnapshot.id.desc())
            .limit(1)
        )
        return self.db.scalar(stmt)
