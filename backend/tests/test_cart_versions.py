from copy import deepcopy

from sqlalchemy.exc import IntegrityError
import pytest

from app.models.device_event import DeviceEvent
from app.models.session_cart import SessionCart
from app.core.security import create_access_token
from test_product_interaction_bundles import shopping, send, MILO, PEPSI
from test_product_interaction_events import _event_payload


def test_changed_transport_identity_retries_event_once(client, shopping, db_session):
    cabinet, _, headers, session = shopping
    payload = _event_payload(cabinet, session, 'stable-commerce-id')
    payload['payload_json']['onset_id'] = 'physical-onset'
    for index in range(3):
        payload['correlation_id'] = f'transport-{index}'
        response = client.post('/api/v1/device-events', json=payload, headers={**headers, 'Idempotency-Key': f'http-{index}'})
        assert response.status_code == 201, response.text
    db_session.expire_all()
    assert db_session.query(DeviceEvent).filter_by(event_id='stable-commerce-id').count() == 1
    cart = db_session.query(SessionCart).one()
    assert cart.total_quantity == 1 and cart.cart_version == 1
    payload['payload_json']['quantity'] = 2
    payload['correlation_id'] = 'conflict'
    assert client.post('/api/v1/device-events', json=payload, headers={**headers, 'Idempotency-Key': 'conflicting-retry'}).status_code == 409
    db_session.expire_all()
    assert db_session.query(SessionCart).one().cart_version == 1


def test_event_identity_database_constraint(client, shopping, db_session):
    assert send(client, shopping, 'db-unique').status_code == 201
    original = db_session.query(DeviceEvent).filter_by(event_id='db-unique').one()
    duplicate = DeviceEvent(cabinet_id=original.cabinet_id, session_id=original.session_id,
                            device_type=original.device_type, device_code=original.device_code,
                            event_type=original.event_type, event_id=original.event_id,
                            correlation_id='different-correlation', payload_json=deepcopy(original.payload_json))
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_bundle_increments_version_once_and_reconnect_has_latest(client, shopping, db_session):
    _, user, _, session = shopping
    items = {MILO: 1, PEPSI: 1}
    assert send(client, shopping, 'child-a', sku=MILO, group='group', items=items).status_code == 201
    assert db_session.query(SessionCart).count() == 0
    assert send(client, shopping, 'child-b', sku=PEPSI, group='group', items=items).status_code == 201
    db_session.expire_all()
    assert db_session.query(SessionCart).one().cart_version == 1
    assert send(client, shopping, 'return-a', action='RETURN', sku=MILO).status_code == 201
    assert send(client, shopping, 'return-a', action='RETURN', sku=MILO).status_code == 201
    db_session.expire_all()
    assert db_session.query(SessionCart).one().cart_version == 2
    for _ in range(2):
        with client.websocket_connect(f'/api/v1/ws/sessions/{session}/temp-cart') as socket:
            socket.send_json({'type': 'authenticate', 'access_token': create_access_token(str(user.id))})
            assert socket.receive_json()['type'] == 'temp_cart.connected'
            snapshot = socket.receive_json()
            assert snapshot['type'] == 'temp_cart.snapshot'
            assert snapshot['data']['cart_version'] == 2
            assert snapshot['data']['total_quantity'] == 1
