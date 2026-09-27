from app.models.user import UserRole


def test_create_cabinet_success(client, user_factory, auth_headers_for_user):
    admin = user_factory(role=UserRole.ADMIN)
    response = client.post(
        "/api/v1/cabinets",
        json={
            "cabinet_code": "CAB-MGMT-001",
            "name": "Management Cabinet 1",
        },
        headers=auth_headers_for_user(admin),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["cabinet_code"] == "CAB-MGMT-001"
    assert data["name"] == "Management Cabinet 1"
    assert data["device_code"] == "PI-CAB-MGMT-001"
    assert data["status"] == "active"


def test_duplicate_cabinet_code_should_fail(client, user_factory, auth_headers_for_user):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    payload = {
        "cabinet_code": "CAB-MGMT-002",
        "name": "Management Cabinet 2",
    }

    first_response = client.post("/api/v1/cabinets", json=payload, headers=headers)
    second_response = client.post("/api/v1/cabinets", json=payload, headers=headers)

    assert first_response.status_code == 201
    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "A cabinet with this cabinet code already exists."


def test_list_cabinets_success(client, user_factory, auth_headers_for_user):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    client.post("/api/v1/cabinets", json={"cabinet_code": "CAB-MGMT-003", "name": "Cabinet 3"}, headers=headers)
    client.post("/api/v1/cabinets", json={"cabinet_code": "CAB-MGMT-004", "name": "Cabinet 4"}, headers=headers)

    response = client.get("/api/v1/cabinets", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert data["total"] >= 2
    assert len(data["items"]) >= 2


def test_rotate_device_credentials_success(client, user_factory, auth_headers_for_user):
    admin = user_factory(role=UserRole.ADMIN)
    headers = auth_headers_for_user(admin)
    create_response = client.post(
        "/api/v1/cabinets",
        json={
            "cabinet_code": "CAB-MGMT-005",
            "name": "Management Cabinet 5",
        },
        headers=headers,
    )
    cabinet_id = create_response.json()["id"]

    response = client.post(f"/api/v1/cabinets/{cabinet_id}/rotate-device-credentials", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert data["cabinet_code"] == "CAB-MGMT-005"
    assert data["device_code"] == "PI-CAB-MGMT-005"
    assert isinstance(data["device_api_key"], str)
    assert len(data["device_api_key"]) > 10
