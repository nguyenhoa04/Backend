from tests.test_device_events_sessions import (
    create_device_event,
    create_session_from_qr,
    create_user,
    create_wallet,
    finalize_cart,
    topup_wallet,
)


def cancel(client, session_id: str, headers: dict[str, str], reason: str = "empty_cart"):
    return client.post(f"/api/v1/sessions/{session_id}/cancel", json={"reason": reason}, headers=headers)


def advance(client, session: dict, headers: dict[str, str], *events: str) -> None:
    for event in events:
        response = create_device_event(client, session["cabinet_id"], session["id"], event, headers)
        assert response.status_code == 201, response.text


def test_cancel_authorized_session(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-auth@example.com", "0907000001")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-001")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    response = cancel(client, session["id"], device_headers, reason="gateway_restarted")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "cancelled"
    assert data["cancel_reason"] == "gateway_restarted"
    assert data["closed_at"] is not None


def test_cancel_empty_session_after_door_closed(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-empty@example.com", "0907000002")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-002")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)
    advance(client, session, device_headers, "unlock_sent", "door_opened", "door_closed")

    response = cancel(client, session["id"], device_headers)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def test_cancel_frees_the_user_and_cabinet_for_a_new_session(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-free@example.com", "0907000003")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-003")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)
    advance(client, session, device_headers, "unlock_sent", "door_opened")

    assert cancel(client, session["id"], device_headers).status_code == 200

    new_session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)
    assert new_session["id"] != session["id"]
    assert new_session["status"] == "authorized"


def test_cancel_also_cancels_unpaid_order_which_can_no_longer_be_paid(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-order@example.com", "0907000004")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-004")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)
    advance(client, session, device_headers, "unlock_sent", "door_opened", "door_closed", "cart_ready")
    order = finalize_cart(client, session["id"], device_headers).json()["order"]

    assert cancel(client, session["id"], device_headers, reason="customer_disputed").status_code == 200

    order_after = client.get(f"/api/v1/orders/{order['id']}").json()
    assert order_after["status"] == "cancelled"
    assert order_after["payment_status"] == "unpaid"
    pay = client.post(f"/api/v1/payments/orders/{order['id']}/pay", json={})
    assert pay.status_code == 409
    wallet = client.get(f"/api/v1/wallets/users/{user['id']}").json()
    assert wallet["balance"] == "100000.00"


def test_cannot_cancel_paid_session(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-paid@example.com", "0907000005")
    create_wallet(client, user["id"])
    topup_wallet(client, user["id"], "100000.00")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-005")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)
    advance(client, session, device_headers, "unlock_sent", "door_opened", "door_closed", "cart_ready")
    order = finalize_cart(client, session["id"], device_headers).json()["order"]
    assert client.post(f"/api/v1/payments/orders/{order['id']}/pay", json={}).status_code == 200

    response = cancel(client, session["id"], device_headers)

    assert response.status_code == 409
    assert "completed" in response.json()["detail"]


def test_cancel_is_idempotent(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-twice@example.com", "0907000006")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-006")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    first = cancel(client, session["id"], device_headers, reason="first")
    second = cancel(client, session["id"], device_headers, reason="second")

    assert first.status_code == second.status_code == 200
    assert second.json()["cancel_reason"] == "first"


def test_failed_session_cannot_be_cancelled(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-failed@example.com", "0907000007")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-007")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)
    advance(client, session, device_headers, "unlock_failed")

    response = cancel(client, session["id"], device_headers)

    assert response.status_code == 409
    assert "failed" in response.json()["detail"]


def test_device_can_only_cancel_its_own_cabinet_sessions(client, cabinet_factory, device_headers, device_headers_for_cabinet):
    user = create_user(client, "cancel-other@example.com", "0907000008")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-008")
    other_cabinet = cabinet_factory(cabinet_code="CAB-CXL-009")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    wrong = cancel(client, session["id"], device_headers_for_cabinet(other_cabinet))
    right = cancel(client, session["id"], device_headers_for_cabinet(cabinet))

    assert wrong.status_code == 409
    assert right.status_code == 200


def test_cancel_requires_device_auth_and_a_reason(client, cabinet_factory, device_headers):
    user = create_user(client, "cancel-auth-required@example.com", "0907000010")
    cabinet = cabinet_factory(cabinet_code="CAB-CXL-010")
    session = create_session_from_qr(client, user["id"], cabinet.cabinet_code, device_headers)

    assert cancel(client, session["id"], {}).status_code == 401
    assert client.post(f"/api/v1/sessions/{session['id']}/cancel", json={}, headers=device_headers).status_code == 422
    assert cancel(client, "00000000-0000-0000-0000-000000000000", device_headers).status_code == 404
