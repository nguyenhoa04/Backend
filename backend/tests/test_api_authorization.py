from uuid import UUID

from app.core.config import settings
from app.models.cabinet import Cabinet
from app.models.device_event import DeviceEvent
from app.models.order import Order
from app.models.user import User, UserRole


def bearer(user: User) -> dict[str, str]:
    from app.core.security import create_access_token

    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


def with_idempotency(headers: dict[str, str], key: str) -> dict[str, str]:
    return {**headers, "Idempotency-Key": key}


def create_session(client, user: User, cabinet, device_headers_for_cabinet):
    from wallet_test_helpers import fund_unlock
    fund_unlock(client, user.id)
    token_response = client.post(
        "/api/v1/qr-access/generate",
        json={"cabinet_code": cabinet.cabinet_code},
        headers=with_idempotency(bearer(user), f"authz-qr-{user.id}-{cabinet.id}"),
    )
    assert token_response.status_code == 201
    token = token_response.json()["token"]
    session_response = client.post(
        "/api/v1/sessions/from-qr",
        json={"token": token, "cabinet_code": cabinet.cabinet_code},
        headers=with_idempotency(
            device_headers_for_cabinet(cabinet),
            f"authz-session-{token}",
        ),
    )
    assert session_response.status_code == 201
    return session_response.json(), token


def create_order(client, user: User, session_id: str):
    return client.post(
        "/api/v1/orders/from-session",
        json={
            "session_id": session_id,
            "items": [
                {
                    "sku_snapshot": "BANANA-BOX",
                    "product_name_snapshot": "Chuối",
                    "unit_price": "25000.00",
                    "quantity": 1,
                }
            ],
        },
        headers=with_idempotency(bearer(user), f"authz-order-{session_id}-{user.id}"),
    )


def test_public_and_cabinet_admin_permissions(
    client, db_session, user_factory, auth_headers_for_user
):
    customer = user_factory(role=UserRole.CUSTOMER)
    operator = user_factory(role=UserRole.OPERATOR)
    admin = user_factory(role=UserRole.ADMIN)

    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/cabinets").status_code == 401

    payload = {"cabinet_code": "CAB-AUTHZ-001", "name": "Protected cabinet"}
    denied = client.post(
        "/api/v1/cabinets",
        json=payload,
        headers=auth_headers_for_user(customer),
    )
    assert denied.status_code == 403
    assert db_session.query(Cabinet).count() == 0

    created = client.post(
        "/api/v1/cabinets",
        json=payload,
        headers=auth_headers_for_user(admin),
    )
    assert created.status_code == 201
    cabinet_id = created.json()["id"]

    assert client.get(
        "/api/v1/cabinets", headers=auth_headers_for_user(customer)
    ).status_code == 403
    assert client.get(
        "/api/v1/cabinets", headers=auth_headers_for_user(operator)
    ).status_code == 200
    assert client.post(
        f"/api/v1/cabinets/{cabinet_id}/rotate-device-credentials",
        headers=auth_headers_for_user(operator),
    ).status_code == 403
    assert client.post(
        f"/api/v1/cabinets/{cabinet_id}/rotate-device-credentials",
        headers=auth_headers_for_user(admin),
    ).status_code == 200


def test_session_cart_and_qr_are_scoped_to_owner_or_staff(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    auth_headers_for_user,
):
    owner = user_factory(role=UserRole.CUSTOMER)
    other = user_factory(role=UserRole.CUSTOMER)
    operator = user_factory(role=UserRole.OPERATOR)
    cabinet = cabinet_factory(cabinet_code="CAB-AUTHZ-SESSION")
    session, token = create_session(client, owner, cabinet, device_headers_for_cabinet)

    session_url = f"/api/v1/sessions/{session['id']}"
    assert client.get(session_url, headers=auth_headers_for_user(owner)).status_code == 200
    assert client.get(session_url, headers=auth_headers_for_user(other)).status_code == 403
    assert client.get(session_url, headers=auth_headers_for_user(operator)).status_code == 200

    assert client.get(
        f"/api/v1/device-telemetry/sessions/{session['id']}/temp-cart",
        headers=auth_headers_for_user(other),
    ).status_code == 403
    assert client.get("/api/v1/sessions", headers=auth_headers_for_user(owner)).status_code == 403
    assert client.get("/api/v1/sessions", headers=auth_headers_for_user(operator)).status_code == 200

    qr_url = f"/api/v1/qr-access/{token}"
    assert client.get(qr_url, headers=auth_headers_for_user(owner)).status_code == 200
    assert client.get(qr_url, headers=auth_headers_for_user(other)).status_code == 403
    assert client.post(
        "/api/v1/qr-access/validate",
        json={"token": token, "cabinet_code": cabinet.cabinet_code},
        headers=auth_headers_for_user(other),
    ).status_code == 403


def test_cross_user_order_creation_is_rejected_before_database_write(
    client,
    db_session,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
):
    owner = user_factory(role=UserRole.CUSTOMER)
    attacker = user_factory(role=UserRole.CUSTOMER)
    operator = user_factory(role=UserRole.OPERATOR)
    cabinet = cabinet_factory(cabinet_code="CAB-AUTHZ-ORDER")
    session, _ = create_session(client, owner, cabinet, device_headers_for_cabinet)

    assert create_order(client, attacker, session["id"]).status_code == 403
    assert create_order(client, operator, session["id"]).status_code == 403
    assert db_session.query(Order).count() == 0

    owner_response = create_order(client, owner, session["id"])
    assert owner_response.status_code == 201
    assert db_session.query(Order).count() == 1


def test_wallet_payment_and_refund_permissions(
    client,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
    auth_headers_for_user,
):
    owner = user_factory(role=UserRole.CUSTOMER)
    other = user_factory(role=UserRole.CUSTOMER)
    operator = user_factory(role=UserRole.OPERATOR)
    admin = user_factory(role=UserRole.ADMIN)
    cabinet = cabinet_factory(cabinet_code="CAB-AUTHZ-PAY")

    wallet_response = client.post(
        f"/api/v1/wallets/users/{owner.id}",
        json={"currency": "VND"},
        headers=auth_headers_for_user(owner),
    )
    assert wallet_response.status_code == 201
    wallet_id = wallet_response.json()["id"]

    assert client.get(
        f"/api/v1/wallets/users/{owner.id}", headers=auth_headers_for_user(other)
    ).status_code == 403
    assert client.get(
        f"/api/v1/wallets/users/{owner.id}", headers=auth_headers_for_user(operator)
    ).status_code == 200
    assert client.post(
        f"/api/v1/wallets/users/{owner.id}/topup",
        json={"amount": "100000.00"},
        headers=with_idempotency(auth_headers_for_user(operator), "operator-topup-denied"),
    ).status_code == 403

    topup = client.post(
        f"/api/v1/wallets/users/{owner.id}/topup",
        json={"amount": "100000.00"},
        headers=with_idempotency(auth_headers_for_user(owner), "owner-topup"),
    )
    assert topup.status_code == 200

    session, _ = create_session(client, owner, cabinet, device_headers_for_cabinet)
    order = create_order(client, owner, session["id"]).json()
    denied_payment = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "cross-user payment"},
        headers=with_idempotency(auth_headers_for_user(other), "cross-user-payment"),
    )
    assert denied_payment.status_code == 403

    wallet_after_denied = client.get(
        f"/api/v1/wallets/users/{owner.id}", headers=auth_headers_for_user(owner)
    ).json()
    assert wallet_after_denied["id"] == wallet_id
    assert wallet_after_denied["balance"] == "100000.00"

    paid = client.post(
        f"/api/v1/payments/orders/{order['id']}/pay",
        json={"description": "owner payment"},
        headers=with_idempotency(auth_headers_for_user(owner), "owner-payment"),
    )
    assert paid.status_code == 200

    attempts_url = f"/api/v1/payments/orders/{order['id']}/attempts"
    assert client.get(attempts_url, headers=auth_headers_for_user(other)).status_code == 403
    assert client.get(attempts_url, headers=auth_headers_for_user(owner)).status_code == 200
    assert client.get(attempts_url, headers=auth_headers_for_user(admin)).status_code == 200

    refund_url = f"/api/v1/payments/orders/{order['id']}/refund"
    refund_body = {"reason": "authorization test"}
    assert client.post(
        refund_url,
        json=refund_body,
        headers=with_idempotency(auth_headers_for_user(owner), "owner-refund-denied"),
    ).status_code == 403
    assert client.post(
        refund_url,
        json=refund_body,
        headers=with_idempotency(auth_headers_for_user(operator), "operator-refund-denied"),
    ).status_code == 403
    assert client.post(
        refund_url,
        json=refund_body,
        headers=with_idempotency(auth_headers_for_user(admin), "admin-refund"),
    ).status_code == 200


def test_strict_device_credentials_are_bound_to_one_cabinet(
    client,
    db_session,
    cabinet_factory,
    device_headers_for_cabinet,
    device_headers,
):
    settings.ALLOW_LEGACY_SHARED_DEVICE_KEY = False
    first = cabinet_factory(cabinet_code="CAB-AUTHZ-DEVICE-1")
    second = cabinet_factory(cabinet_code="CAB-AUTHZ-DEVICE-2")

    payload = {
        "cabinet_id": str(first.id),
        "device_type": "raspberry_pi",
        "device_code": first.device_code,
        "event_type": "device_online",
        "payload_json": {"source": "authorization-test"},
    }
    denied = client.post(
        "/api/v1/device-events",
        json=payload,
        headers=with_idempotency(device_headers, "legacy-shared-key-denied"),
    )
    assert denied.status_code == 401
    assert db_session.query(DeviceEvent).count() == 0

    identity = client.get(
        "/api/v1/device/cabinet",
        headers=device_headers_for_cabinet(first),
    )
    assert identity.status_code == 200
    assert identity.json()["id"] == str(first.id)

    wrong_cabinet_payload = {
        **payload,
        "cabinet_id": str(second.id),
        "device_code": second.device_code,
    }
    wrong_cabinet = client.post(
        "/api/v1/device-events",
        json=wrong_cabinet_payload,
        headers=with_idempotency(device_headers_for_cabinet(first), "wrong-cabinet-event"),
    )
    assert wrong_cabinet.status_code == 409
    assert db_session.query(DeviceEvent).count() == 0

    accepted = client.post(
        "/api/v1/device-events",
        json=payload,
        headers=with_idempotency(device_headers_for_cabinet(first), "bound-device-event"),
    )
    assert accepted.status_code == 201
    assert db_session.query(DeviceEvent).count() == 1


def test_wrong_device_cannot_finalize_another_cabinets_session(
    client,
    db_session,
    cabinet_factory,
    device_headers_for_cabinet,
    user_factory,
):
    settings.ALLOW_LEGACY_SHARED_DEVICE_KEY = False
    owner = user_factory(role=UserRole.CUSTOMER)
    first = cabinet_factory(cabinet_code="CAB-AUTHZ-FINALIZE-1")
    second = cabinet_factory(cabinet_code="CAB-AUTHZ-FINALIZE-2")
    session, _ = create_session(client, owner, first, device_headers_for_cabinet)

    response = client.post(
        f"/api/v1/sessions/{session['id']}/finalize-cart",
        json={
            "items": [
                {
                    "sku": "BANANA-BOX",
                    "name": "Chuối",
                    "quantity": 1,
                    "unit_price": "25000.00",
                }
            ]
        },
        headers=with_idempotency(
            device_headers_for_cabinet(second),
            "wrong-device-finalize",
        ),
    )

    assert response.status_code == 409
    assert db_session.query(Order).filter(Order.session_id == UUID(session["id"])).count() == 0
