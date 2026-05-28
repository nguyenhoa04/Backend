from app.models.shopping_session import ShoppingSession, ShoppingSessionStatus


def test_open_cabinet_creates_active_session(client, cabinet_factory, user_factory, auth_headers_for_user):
    cabinet_factory(cabinet_code="cabinet_001")
    user = user_factory()

    response = client.post(
        "/api/v1/sessions/open",
        json={"cabinet_id": "cabinet_001"},
        headers=auth_headers_for_user(user),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["session_id"]
    assert data["cabinet_id"] == "cabinet_001"
    assert data["opened_at"]
    assert data["status"] == "active"


def test_open_cabinet_conflicts_when_cabinet_is_in_use(
    client,
    db_session,
    cabinet_factory,
    user_factory,
    auth_headers_for_user,
):
    cabinet = cabinet_factory(cabinet_code="cabinet_001")
    first_user = user_factory(email="first-open@example.com")
    second_user = user_factory(email="second-open@example.com")
    db_session.add(
        ShoppingSession(
            session_code="SES-ACTIVE-001",
            user_id=first_user.id,
            cabinet_id=cabinet.id,
            status=ShoppingSessionStatus.ACTIVE,
        )
    )
    db_session.commit()

    response = client.post(
        "/api/v1/sessions/open",
        json={"cabinet_id": "cabinet_001"},
        headers=auth_headers_for_user(second_user),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Cabinet is currently in use"


def test_open_cabinet_requires_bearer_token(client, cabinet_factory):
    cabinet_factory(cabinet_code="cabinet_001")

    response = client.post("/api/v1/sessions/open", json={"cabinet_id": "cabinet_001"})

    assert response.status_code == 401


def test_open_cabinet_with_unknown_cabinet_returns_not_found(client, user_factory, auth_headers_for_user):
    user = user_factory()

    response = client.post(
        "/api/v1/sessions/open",
        json={"cabinet_id": "missing_cabinet"},
        headers=auth_headers_for_user(user),
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Cabinet not found."
