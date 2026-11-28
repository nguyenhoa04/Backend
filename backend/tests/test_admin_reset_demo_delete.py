"""Hard delete is exercised against a verified disposable academic runtime."""
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models.cabinet import Cabinet
from app.models.user import User, UserRole
from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
from app.models.device_telemetry_raw import DeviceTelemetryRaw
from app.models.session_reset import SessionReset
from app.schemas.session_reset import ResetSessionRequest, ResetAckRequest, HardDeleteSessionRequest
from app.services.session_reset_service import SessionResetService
from test_academic_demo import demo


def test_verified_isolated_academic_database_can_delete_only_after_ack(demo, monkeypatch):
    engine, _ = demo
    monkeypatch.setattr(settings, 'ADMIN_SESSION_HARD_DELETE_ENABLED', True)
    with Session(engine, expire_on_commit=False) as db:
        admin = User(email='reset-admin-fixture@example.invalid', full_name='TEST ONLY Admin',
            password_hash='TEST ONLY', role=UserRole.ADMIN)
        cabinet = Cabinet(cabinet_code='RESET-DEMO', name='TEST ONLY Cabinet')
        db.add_all([admin, cabinet]); db.flush()
        session = ShoppingSession(session_code='RESET-DEMO-SESSION', cabinet_id=cabinet.id, user_id=admin.id,
            status=ShoppingSessionStatus.PENDING_CHECKOUT)
        db.add(session); db.flush()
        sid = session.id
        db.add(DeviceTelemetryRaw(cabinet_id=cabinet.id, session_id=sid, sensor_type='hardware_status',
            occurred_at_device=datetime.now(timezone.utc), received_at_backend=datetime.now(timezone.utc),
            payload_json={'door_state':'closed','lock_state':'locked','relay_state':'off','is_online':True}))
        db.commit()
        service = SessionResetService(db)
        assert service.hard_delete_enabled()
        body = {'reason':'TEST ONLY isolated reset', 'confirm_session_code':session.session_code}
        operation = service.request(sid, admin.id, ResetSessionRequest(**body))
        service.acknowledge(UUID(operation['operation_id']), cabinet.id, ResetAckRequest(
            session_id=sid, outcome='COMPLETED', door_state='closed', lock_state='locked', is_online=True,
            observed_at=datetime.now(timezone.utc), cleanup_receipt={'operation_id':operation['operation_id'], 'session_id':str(sid),'complete':True}))
        response = service.hard_delete(sid, admin.id, HardDeleteSessionRequest(**body, confirm_hard_delete=True))
        assert response['hard_deleted_at'] is not None
        assert db.get(ShoppingSession, sid) is None
        assert db.scalar(select(SessionReset)).session_id == sid
        assert db.scalar(select(DeviceTelemetryRaw)).session_id == sid
