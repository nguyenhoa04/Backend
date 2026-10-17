"""Task 7A.2: actual registry/migration/API contracts; approvals are TEST FIXTURES ONLY."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier, Event
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select, update, delete, text, func
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.base import Base
from app.models.terms_acceptance import TermsAcceptance
from app.models.user import User
from app.models.verified_terms import TermsDocument, TermsPolicyState, TermsConsentEvidence
from app.services.terms_document_service import TermsDocumentService, TermsConsentError, content_hash
from app.services.terms_acceptance_service import TermsAcceptanceService
from app.services.unlock_guard_service import UnlockGuardService
from test_historical_migration_repairs import migrated_database, upgrade, downgrade
from test_wallet_balance_guard import unlock_case
from terms_fixtures import TEST_CONTENT, TEST_HASH, publish_test_terms, accept_test_terms


@pytest.fixture
def registry_case(migrated_database, monkeypatch):
    engine, config = migrated_database
    upgrade(migrated_database, "20261016_0018")
    user_id = uuid4()
    legacy_id = uuid4()
    with Session(engine) as db:
        db.add(User(id=user_id, email=f"{user_id}@example.com", full_name="TEST FIXTURE", password_hash="fixture"))
        db.flush()
        db.add(TermsAcceptance(id=legacy_id, user_id=user_id, terms_version="legacy-version", acceptance_source="test_fixture"))
        db.commit()
        before = db.execute(select(TermsAcceptance.__table__)).all()
    upgrade(migrated_database, "20261017_0019")
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: TEST_CONTENT)
    yield engine, config, user_id, before


def draft(db, version="fixture-v1"):
    return TermsDocumentService(db).create_draft(version=version,
        document_url=f"https://terms.invalid/TEST-FIXTURE/{version}.txt", body=TEST_CONTENT,
        approver_identity="TEST FIXTURE ONLY", approval_reference="TEST FIXTURE ONLY",
        approval_timestamp=datetime(2026, 10, 17, tzinfo=timezone.utc))


def publish(db, version="fixture-v1"):
    registry = TermsDocumentService(db)
    item = draft(db, version)
    return registry.approve(item.id, expected_generation=registry.generation())


def consent(db, user_id, version="fixture-v1", digest=TEST_HASH):
    return TermsAcceptanceService(db).record(user_id, version, displayed_content_hash=digest, source="test_fixture")


def test_additive_upgrade_legacy_preservation_and_safe_empty_roundtrip(registry_case):
    engine, config, user, before = registry_case
    with Session(engine) as db:
        assert db.execute(select(TermsAcceptance.__table__)).all() == before
        service = TermsAcceptanceService(db)
        assert service.get_current(user) is None
        assert db.scalar(select(func.count()).select_from(TermsDocument)) == 0
        assert db.get(TermsPolicyState, 1).generation == 0
    command.downgrade(config, "20261016_0018")
    command.upgrade(config, "20261017_0019")
    with engine.connect() as conn:
        assert conn.execute(select(TermsAcceptance.__table__)).all() == before
        assert compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True, "include_object": lambda obj, name, kind, reflected, compare_to: kind != "table" or name in {"terms_documents", "terms_policy_state", "terms_consent_evidence"}}), Base.metadata) == []


def test_no_approval_config_is_not_approval_even_flag_off(registry_case, monkeypatch):
    engine, _, user, _ = registry_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    monkeypatch.setattr(settings, "PURCHASE_TERMS_DOCUMENT_SHA256", TEST_HASH)
    with Session(engine) as db, pytest.raises(TermsConsentError, match="No approved"):
        consent(db, user)


def test_server_timestamp_snapshots_and_duplicate_replay_without_fetch(registry_case, monkeypatch):
    engine, _, user, before = registry_case
    with Session(engine) as db:
        doc = publish(db)
        accepted = consent(db, user)
        assert accepted.accepted_at and accepted.document_id == doc.id
        assert accepted.document_url == doc.document_url and accepted.document_sha256 == TEST_HASH
        assert accepted.displayed_content_hash == TEST_HASH
        original = (accepted.id, accepted.accepted_at, accepted.document_url)
        monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: (_ for _ in ()).throw(OSError("offline")))
        assert TermsAcceptanceService(db).is_current_accepted(user)
        replay = consent(db, user)
        assert (replay.id, replay.accepted_at, replay.document_url) == original
        assert db.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 1
        assert db.execute(select(TermsAcceptance.__table__)).all() == before


@pytest.mark.parametrize("version,digest,code", [("unknown", TEST_HASH, "TERMS_VERSION_STALE"),
    ("fixture-v1", "0" * 64, "TERMS_CONTENT_MISMATCH"), ("fixture-v1", None, "TERMS_CONTENT_HASH_REQUIRED")])
def test_reject_invalid_client_proof(registry_case, version, digest, code):
    engine, _, user, _ = registry_case
    with Session(engine) as db:
        publish(db)
        with pytest.raises(TermsConsentError) as exc:
            consent(db, user, version, digest)
        assert exc.value.code == code
        db.rollback()
        assert db.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 0


@pytest.mark.parametrize("failure", ["altered", "offline"])
def test_integrity_failure_logs_and_preserves_existing_acceptance(registry_case, monkeypatch, caplog, failure):
    engine, _, user, _ = registry_case
    with Session(engine) as db:
        publish(db)
        consent(db, user)
        other = User(email=f"{uuid4()}@example.com", full_name="TEST FIXTURE", password_hash="fixture")
        db.add(other)
        db.commit()
        def fetch(url):
            if failure == "offline":
                raise OSError("offline")
            return TEST_CONTENT + b"altered"
        monkeypatch.setattr("app.services.terms_document_service.fetch_document", fetch)
        with pytest.raises(TermsConsentError) as exc:
            consent(db, other.id)
        assert exc.value.code == "TERMS_CONTENT_UNAVAILABLE"
        db.rollback()
        assert TermsAcceptanceService(db).is_current_accepted(user)
        assert not TermsAcceptanceService(db).is_current_accepted(other.id)
        assert any(getattr(record, "event", None) == "TERMS_INTEGRITY_FAILURE" for record in caplog.records)


@pytest.mark.parametrize("operation", ["consent_update", "consent_delete", "document_hash", "document_url", "document_delete", "clear_policy", "generation", "orphan_approval"])
def test_database_immutability_guards(registry_case, operation):
    engine, config, user, _ = registry_case
    with Session(engine) as db:
        doc = publish(db)
        accepted = consent(db, user)
        other = draft(db, "fixture-other")
        db.commit()
        statements = {
            "consent_update": update(TermsConsentEvidence).values(document_url="https://altered.invalid"),
            "consent_delete": delete(TermsConsentEvidence),
            "document_hash": update(TermsDocument).where(TermsDocument.id == doc.id).values(document_sha256="0" * 64),
            "document_url": update(TermsDocument).where(TermsDocument.id == doc.id).values(document_url="https://altered.invalid"),
            "document_delete": delete(TermsDocument).where(TermsDocument.id == doc.id),
            "clear_policy": update(TermsPolicyState).values(current_document_id=None, generation=0),
            "generation": update(TermsPolicyState).values(generation=99),
            "orphan_approval": update(TermsDocument).where(TermsDocument.id == other.id).values(status="APPROVED", approved_at=func.now()),
        }
        with pytest.raises(DBAPIError):
            db.execute(statements[operation])
            db.commit()
        db.rollback()
        assert TermsAcceptanceService(db).get_current(user).id == accepted.id
    with pytest.raises(RuntimeError, match="history exists"):
        command.downgrade(config, "20261016_0018")
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 1


def test_switch_requires_new_consent_and_preserves_history(registry_case):
    engine, _, user, _ = registry_case
    with Session(engine) as db:
        old = publish(db)
        original = consent(db, user)
        new = publish(db, "fixture-v2")
        assert db.get(TermsDocument, old.id).status == "SUPERSEDED"
        assert not TermsAcceptanceService(db).is_current_accepted(user)
        with pytest.raises(TermsConsentError):
            consent(db, user)
        db.rollback()
        current = consent(db, user, "fixture-v2")
        assert current.id != original.id and current.document_id == new.id
        assert db.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 2
        with pytest.raises(TermsConsentError):
            TermsDocumentService(db).approve(old.id, expected_generation=2)


def test_concurrent_approvals_have_exactly_one_winner(registry_case, monkeypatch):
    engine, _, _, _ = registry_case
    with Session(engine) as db:
        ids = [draft(db, f"fixture-{i}").id for i in range(2)]
        db.commit()
    barrier = Barrier(2)
    def fetch(url):
        barrier.wait(timeout=10)
        return TEST_CONTENT
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", fetch)
    def approve(identity):
        with Session(engine) as db:
            try:
                TermsDocumentService(db).approve(identity, expected_generation=0)
                return "approved"
            except TermsConsentError as exc:
                db.rollback()
                return exc.code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(approve, ids)) == ["TERMS_GENERATION_STALE", "approved"]
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(TermsDocument).where(TermsDocument.status == "APPROVED")) == 1
        assert db.get(TermsPolicyState, 1).generation == 1


def test_concurrent_acceptance_replays_once(registry_case, monkeypatch):
    engine, _, user, _ = registry_case
    with Session(engine) as db:
        publish(db)
    barrier = Barrier(2)
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: (barrier.wait(timeout=10), TEST_CONTENT)[1])
    def accept(_):
        with Session(engine) as db:
            return consent(db, user).id
    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(accept, range(2)))
    assert ids[0] == ids[1]


def test_version_change_during_fetch_rejects_stale_consent(registry_case, monkeypatch):
    engine, _, user, _ = registry_case
    with Session(engine) as db:
        publish(db)
        candidate = draft(db, "fixture-v2")
        candidate_id = candidate.id
        db.commit()
    switched = False
    def fetch(url):
        nonlocal switched
        if not switched:
            switched = True
            with Session(engine) as other:
                TermsDocumentService(other).approve(candidate_id, expected_generation=1)
        return TEST_CONTENT
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", fetch)
    with Session(engine) as db:
        with pytest.raises(TermsConsentError) as exc:
            consent(db, user)
        assert exc.value.code == "TERMS_VERSION_STALE"
        db.rollback()
        assert db.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 0


def test_failed_publication_has_no_partial_switch(registry_case, monkeypatch):
    engine, _, _, _ = registry_case
    with Session(engine) as db:
        doc = publish(db)
        candidate = draft(db, "fixture-v2")
        db.commit()
        monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: b"altered")
        with pytest.raises(TermsConsentError):
            TermsDocumentService(db).approve(candidate.id, expected_generation=1)
        db.rollback()
        assert TermsDocumentService(db).current().id == doc.id
        assert db.get(TermsPolicyState, 1).generation == 1


@pytest.mark.parametrize("body", [b"", b"\xef\xbb\xbftext", b"a\r\n", b"a\0b", b"\xff"])
def test_invalid_utf8_profile(body):
    with pytest.raises((ValueError, UnicodeError)):
        content_hash(body)


def test_api_zero_approval_proof_errors_history_and_owner_scope(client, db_session, user_factory, auth_headers_for_user, monkeypatch):
    user, other = user_factory(), user_factory()
    headers = auth_headers_for_user(user)
    old = TermsAcceptance(user_id=user.id, terms_version="legacy-only", acceptance_source="test_fixture")
    db_session.add(old)
    db_session.commit()
    assert client.get("/api/v1/terms/current").json()["approved_document"] is None
    payload = {"terms_version": "unknown", "displayed_content_hash": TEST_HASH}
    assert client.post("/api/v1/terms/acceptance", headers=headers, json=payload).json()["error"]["code"] == "TERMS_NOT_APPROVED"
    assert client.post("/api/v1/terms/acceptance", headers=headers, json={"terms_version": "legacy-only"}).status_code == 422
    doc = publish_test_terms(db_session)
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: TEST_CONTENT)
    metadata = client.get("/api/v1/terms/current").json()
    assert metadata["approved_document"]["id"] == str(doc.id)
    payload["terms_version"] = doc.terms_version
    payload["accepted_at"] = "1900-01-01T00:00:00Z"
    result = client.post("/api/v1/terms/acceptance", headers=headers, json=payload)
    assert result.status_code == 200 and not result.json()["accepted_at"].startswith("1900")
    history = client.get("/api/v1/terms/history", headers=headers).json()
    assert history["total"] == 2
    legacy = next(item for item in history["items"] if not item["verified"])
    assert legacy["document_url"] is None and legacy["document_sha256"] is None
    assert client.get("/api/v1/terms/history", headers=auth_headers_for_user(other)).json()["total"] == 0
    assert not client.get("/api/v1/terms/acceptance", headers=auth_headers_for_user(other)).json()["accepted"]
    assert client.get("/api/v1/terms/history").status_code == 401


def test_terms_primary_zero_topup_and_feature_off_unlock(unlock_case, monkeypatch):
    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    c["fund"](100000)
    response = c["unlock"]("static")
    details = response.json()["error"]["details"]
    assert response.status_code == 409 and details["primary_reason"] == "TERMS_REQUIRED"
    assert details["blockers"] == ["TERMS_REQUIRED"] and details["terms_required"]
    assert details["required_topup"] == 0
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", False)
    assert c["unlock"]("static").status_code == 201


def test_terms_rotation_cancels_pending_authorization(unlock_case, monkeypatch, device_headers_for_cabinet):
    c = unlock_case
    c["fund"](100000)
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    accept_test_terms(c["db_session"], c["user"].id)
    assert c["unlock"]("static").status_code == 201
    publish_test_terms(c["db_session"], "TEST-FIXTURE-NEW-VERSION")
    response = c["client"].get("/api/v1/device/pending-unlock", headers=device_headers_for_cabinet(c["cabinet"]))
    assert response.status_code == 200 and response.json() is None


@pytest.mark.parametrize("flow", ["static", "dynamic"])
def test_all_blockers_order_and_compatibility_fields(unlock_case, monkeypatch, flow):
    from app.models.order import Order, OrderStatus, OrderPaymentStatus
    from app.models.debt import Debt
    c = unlock_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    monkeypatch.setattr(settings, "MIN_WALLET_BALANCE_TO_UNLOCK", 20000)
    wallet = c["fund"](0)
    order = Order(user_id=c["user"].id, order_code=uuid4().hex,
        status=OrderStatus.CONFIRMED, payment_status=OrderPaymentStatus.UNPAID,
        subtotal_amount=10000, final_amount=10000, wallet_id=wallet.id)
    db = c["db_session"]
    db.add(order)
    db.flush()
    db.add(Debt(user_id=c["user"].id, order_id=order.id, original_amount=10000,
        remaining_amount=10000, status="OPEN"))
    db.commit()
    error = c["unlock"](flow).json()["error"]
    details = error["details"]
    expected = ["UNPAID_ORDER_EXISTS", "OUTSTANDING_DEBT", "INSUFFICIENT_BALANCE_TO_UNLOCK", "TERMS_REQUIRED"]
    assert error["code"] == details["primary_reason"] == "UNPAID_ORDER_EXISTS"
    assert details["blockers"] == expected and details["terms_required"]
    assert details["required_topup"] == 30000 and details["debt_total"] == 10000
    summary = c["client"].get("/api/v1/debts/summary", headers=c["headers"]).json()
    assert summary["blockers"] == expected and summary["terms_required"]
    assert not summary["purchase_eligible"]


def test_authorization_holds_registry_lock_through_commit(registry_case, monkeypatch):
    """Publication waits for admission, then pending polling rejects the old consent."""
    from app.models.cabinet import Cabinet
    from app.models.wallet import Wallet
    from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus
    from app.services.shopping_session_service import ShoppingSessionService
    engine, _, user, _ = registry_case
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    with Session(engine) as db:
        publish(db)
        consent(db, user)
        cabinet = Cabinet(cabinet_code=f"TEST-{uuid4().hex[:8]}", name="TEST FIXTURE ONLY")
        db.add_all([cabinet, Wallet(user_id=user, balance=100000)])
        candidate = draft(db, "fixture-v2")
        db.commit()
        cabinet_id, document_id = cabinet.id, candidate.id
    admission_locked = Event()
    publishing = Event()
    published = Event()
    def authorize():
        with Session(engine) as db:
            UnlockGuardService(db).validate(user, cabinet_id)
            admission_locked.set()
            assert publishing.wait(timeout=10)
            assert not published.is_set()
            session = ShoppingSession(user_id=user, cabinet_id=cabinet_id, session_code=uuid4().hex,
                status=ShoppingSessionStatus.AUTHORIZED)
            db.add(session)
            db.commit()
            return session.id
    def rotate():
        assert admission_locked.wait(timeout=10)
        # Prove the guard holds the policy lock before allowing its commit.
        with Session(engine) as probe:
            with pytest.raises(DBAPIError) as exc:
                if engine.dialect.name == "postgresql":
                    probe.execute(select(TermsPolicyState).where(TermsPolicyState.id == 1).with_for_update(nowait=True))
                else:
                    probe.execute(text("PRAGMA busy_timeout=0"))
                    probe.execute(update(TermsPolicyState).values(generation=TermsPolicyState.generation))
            if engine.dialect.name == "postgresql":
                assert exc.value.orig.sqlstate == "55P03"
            else:
                assert "locked" in str(exc.value).lower()
            probe.rollback()
            if engine.dialect.name == "sqlite":
                # Restore the pooled connection after the deliberate NOWAIT probe.
                probe.execute(text("PRAGMA busy_timeout=5000"))
                probe.rollback()
        publishing.set()
        with Session(engine) as db:
            TermsDocumentService(db).approve(document_id, expected_generation=1)
            published.set()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(authorize)
        second = pool.submit(rotate)
        session_id = first.result(timeout=20)
        second.result(timeout=20)
    assert published.is_set()
    with Session(engine) as db:
        assert not TermsAcceptanceService(db).is_current_accepted(user)
        result = ShoppingSessionService(db).get_authorized_session_for_cabinet(cabinet_id)
        assert result is None
        assert db.get(ShoppingSession, session_id).status == ShoppingSessionStatus.CANCELLED


def test_dynamic_qr_acquires_policy_before_owner_lock(unlock_case, monkeypatch):
    c = unlock_case
    c["fund"](100000)
    monkeypatch.setattr(settings, "DEBT_SETTLEMENT_ENABLED", True)
    accept_test_terms(c["db_session"], c["user"].id)
    calls = []
    original_policy = TermsDocumentService.lock_policy
    import app.services.shopping_session_service as sessions
    original_row = sessions.lock_row
    def policy(self, **kwargs):
        calls.append("policy")
        return original_policy(self, **kwargs)
    def row(db, model, identity):
        calls.append(model.__tablename__)
        return original_row(db, model, identity)
    monkeypatch.setattr(TermsDocumentService, "lock_policy", policy)
    monkeypatch.setattr(sessions, "lock_row", row)
    assert c["unlock"]("dynamic").status_code == 201
    assert calls.index("policy") < calls.index("users")


@pytest.mark.parametrize("path", ["/api/v1/auth/register", "/api/v1/users"])
def test_registration_proof_failure_rolls_back_identity(client, db_session, monkeypatch, path):
    doc = publish_test_terms(db_session)
    monkeypatch.setattr("app.services.terms_document_service.fetch_document", lambda url: TEST_CONTENT)
    payload = {"email": f"{uuid4()}@example.com", "full_name": "TEST FIXTURE", "password": "test-password",
        "terms_version": doc.terms_version, "displayed_content_hash": "0" * 64}
    response = client.post(path, json=payload)
    assert response.status_code == 409 and response.json()["error"]["code"] == "TERMS_CONTENT_MISMATCH"
    assert db_session.scalar(select(User).where(User.email == payload["email"])) is None
    payload.pop("displayed_content_hash")
    assert client.post(path, json=payload).status_code in (409, 422)
    payload.pop("terms_version")
    assert client.post(path, json=payload).status_code == 201


@pytest.mark.parametrize("operation", ["publication", "acceptance"])
def test_commit_failure_cannot_partially_publish_or_accept(registry_case, operation):
    from sqlalchemy import event
    engine, _, user, before = registry_case
    with Session(engine) as db:
        original = publish(db)
        original_id = original.id
        candidate = draft(db, "fixture-v2")
        db.commit()
        candidate_id = candidate.id
        def fail(session):
            raise RuntimeError("TEST FIXTURE simulated commit failure")
        event.listen(db, "before_commit", fail)
        try:
            with pytest.raises(RuntimeError, match="simulated commit failure"):
                if operation == "publication":
                    TermsDocumentService(db).approve(candidate_id, expected_generation=1)
                else:
                    consent(db, user)
        finally:
            event.remove(db, "before_commit", fail)
            db.rollback()
        assert TermsDocumentService(db).current().id == original_id
        assert db.get(TermsPolicyState, 1).generation == 1
        assert db.get(TermsDocument, candidate_id).status == "DRAFT"
        assert db.scalar(select(func.count()).select_from(TermsConsentEvidence)) == 0
        assert db.execute(select(TermsAcceptance.__table__)).all() == before


def test_operator_publication_runs_in_standalone_process(registry_case, tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys
    engine, _, user, before = registry_case
    body = tmp_path / "TEST-FIXTURE-ONLY.txt"
    body.write_bytes(TEST_CONTENT)
    script = '''
import sys
from unittest.mock import patch
from app.cli.terms_documents import main
# TEST FIXTURE ONLY: no external legal document is approved by this test.
with patch("app.services.terms_document_service.fetch_document", return_value=open(sys.argv[2], "rb").read()):
    main()
'''
    arguments = [sys.executable, "-B", "-c", script, "--file", str(body),
        "--version", "TEST-FIXTURE-ONLY-v1", "--url", "https://terms.invalid/TEST-FIXTURE-ONLY.txt",
        "--sha256", TEST_HASH, "--approver", "TEST FIXTURE ONLY",
        "--approval-reference", "TEST FIXTURE ONLY", "--approval-timestamp", "2026-10-17T00:00:00+00:00",
        "--expected-generation", "0"]
    env = {**os.environ, "DATABASE_URL": engine.url.render_as_string(hide_password=False),
        "AUTO_CREATE_TABLES": "false", "DEBT_SETTLEMENT_ENABLED": "false",
        "DEBT_PROCESSING_JOB_ENABLED": "false", "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(arguments, cwd=Path(__file__).parents[1], env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    with Session(engine) as db:
        assert TermsDocumentService(db).current().terms_version == "TEST-FIXTURE-ONLY-v1"
        assert db.execute(select(TermsAcceptance.__table__)).all() == before


def test_publication_result_identifies_its_own_committed_version(registry_case, monkeypatch):
    engine, _, _, _ = registry_case
    with Session(engine) as db:
        candidate = draft(db)
        identity = candidate.id
        original_commit = db.commit
        def commit_then_rotate():
            original_commit()
            with Session(engine) as next_publisher:
                publish(next_publisher, "fixture-v2")
        monkeypatch.setattr(db, "commit", commit_then_rotate)
        result = TermsDocumentService(db).approve(identity, expected_generation=0)
        assert result.id == identity and result.terms_version == "fixture-v1"
        assert TermsDocumentService(db).current().terms_version == "fixture-v2"
        assert db.get(TermsPolicyState, 1).generation == 2
