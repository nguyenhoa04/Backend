from types import SimpleNamespace

import session_controller as session_controller_module
from models import HardwareStatus, SessionContext, UartMessage
from product_catalog import load_default_catalog
from session_context import SessionContextStore
from session_controller import SessionController
from stable_weight import StableWeightEngine
from temp_cart import TempCart


def build_minimal_controller() -> SessionController:
    controller = SessionController.__new__(SessionController)
    controller._settings = SimpleNamespace(
        primary_shelf_id=1,
        weight_stability_resample_seconds=0.5,
        lock_close_is_door_close=False,
    )
    controller._hardware = HardwareStatus(
        cabinet_code="CAB-DEMO-001",
        device_code="PI-CAB-DEMO-001",
    )
    controller._sessions = SessionContextStore()
    controller._online_event_sent = True
    controller._offline_event_sent = False
    controller._last_device_seen_monotonic = 0.0
    controller._last_weight_sample_monotonic = 0.0
    controller._finalize_review_logged_for = None
    controller._emit_online_event_once = lambda: None
    return controller


def test_non_primary_shelf_does_not_feed_cart_weight_engine() -> None:
    controller = build_minimal_controller()
    received: list[float | None] = []
    controller._handle_weight = received.append

    controller._handle_uart_message(
        UartMessage(
            kind="weight",
            raw="SHELF_2: TOTAL=250.0",
            value=250.0,
            payload={"shelf_id": 2},
        )
    )

    assert received == []
    assert controller.hardware_status.current_weight_g is None


def test_primary_shelf_feeds_cart_weight_engine() -> None:
    controller = build_minimal_controller()
    received: list[float | None] = []
    controller._handle_weight = received.append

    controller._handle_uart_message(
        UartMessage(
            kind="weight",
            raw="SHELF_1: TOTAL=341.0",
            value=341.0,
            payload={"shelf_id": 1},
        )
    )

    assert received == [341.0]


def test_quiet_weight_is_resampled_after_configured_interval(monkeypatch) -> None:
    controller = build_minimal_controller()
    controller._hardware.current_weight_g = -5.0
    controller._last_weight_sample_monotonic = 10.0
    received: list[float | None] = []
    controller._handle_weight = received.append

    monkeypatch.setattr(session_controller_module.time, "monotonic", lambda: 10.49)
    controller._resample_quiet_weight()
    assert received == []

    monkeypatch.setattr(session_controller_module.time, "monotonic", lambda: 10.50)
    controller._resample_quiet_weight()
    assert received == [-5.0]
    assert controller._last_weight_sample_monotonic == 10.50


def test_esp32_session_message_is_recorded_without_state_transition() -> None:
    controller = build_minimal_controller()

    controller._handle_uart_message(
        UartMessage(kind="session", raw="SESSION: started", text="started")
    )

    assert controller.hardware_status.latest_event == "esp32_session_started"


def test_force_finalize_queues_door_closed_before_finalizing() -> None:
    controller = build_minimal_controller()
    controller._cart = TempCart()
    controller._sessions.start(
        SessionContext(
            session_id="session-1",
            session_code="SESSION-1",
            cabinet_id="cabinet-1",
            cabinet_code="CAB-DEMO-001",
            qr_token=None,
            status="shopping",
        )
    )
    events: list[tuple[str, str, dict]] = []
    controller._send_device_event = lambda event_type, session_id, payload_json=None: (
        events.append((event_type, session_id, payload_json or {})) or True
    )
    finalize_calls: list[bool] = []
    controller._maybe_finalize_session = lambda force=False: finalize_calls.append(force)

    controller.force_finalize()

    assert events == [
        (
            "door_closed",
            "session-1",
            {
                "empty_cart": True,
                "uncertain_events": 0,
                "forced": True,
                "source": "gateway_console",
            },
        )
    ]
    assert controller.session is not None
    assert controller.session.door_closed_at is not None
    assert finalize_calls == [True]


def test_uncertain_empty_cart_is_not_reported_as_safe_empty_cart() -> None:
    controller = build_minimal_controller()
    controller._cart = TempCart()
    controller._cart.increment_uncertain()

    assert controller._door_closed_payload() == {
        "empty_cart": False,
        "uncertain_events": 1,
    }


def test_uncertain_event_blocks_automatic_checkout() -> None:
    controller = build_minimal_controller()
    controller._settings.block_finalize_on_uncertain = True
    controller._settings.session_finalize_delay_seconds = 0.0
    controller._cart = TempCart()
    controller._cart.add_item(load_default_catalog().get_by_sku("ovaltine"), 1)
    controller._cart.increment_uncertain()
    controller._sessions.start(
        SessionContext(
            session_id="session-review",
            session_code="SESSION-REVIEW",
            cabinet_id="cabinet-1",
            cabinet_code="CAB-DEMO-001",
            qr_token=None,
            status="shopping",
            door_closed_at=session_controller_module.utc_now(),
        )
    )
    sent_events: list[str] = []
    controller._send_device_event = (
        lambda event_type, session_id, payload_json=None: sent_events.append(event_type) or True
    )
    controller._backend = SimpleNamespace(
        finalize_cart=lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("finalize_cart must not run for an uncertain cart")
        )
    )
    telemetry_pushes: list[dict] = []
    controller._telemetry = SimpleNamespace(
        push_if_needed=lambda **kwargs: telemetry_pushes.append(kwargs)
    )

    controller._maybe_finalize_session(force=True)
    controller._maybe_finalize_session(force=True)

    assert sent_events == []
    assert controller.session is not None
    assert controller.session.finalize_started is False
    assert controller.hardware_status.sync_state == "review_required"
    assert "automatic checkout blocked" in controller.hardware_status.sync_message
    assert len(telemetry_pushes) == 1


def test_gateway_recovers_shopping_session_after_restart() -> None:
    controller = build_minimal_controller()
    recovered = SessionContext(
        session_id="session-recovered",
        session_code="SESSION-RECOVERED",
        cabinet_id="cabinet-1",
        cabinet_code="CAB-DEMO-001",
        qr_token=None,
        status="shopping",
    )
    controller._backend = SimpleNamespace(get_active_session=lambda: recovered)
    controller._cart = TempCart()
    controller._cart.add_item(load_default_catalog().get_by_sku("ovaltine"), 1)
    reset_weights: list[float | None] = []
    controller._weight_engine = SimpleNamespace(
        reset=lambda initial_baseline_g=None: reset_weights.append(initial_baseline_g)
    )
    controller._hardware.current_weight_g = 337.0

    controller._recover_active_session()

    assert controller.session is recovered
    assert controller.hardware_status.active_session_id == "session-recovered"
    assert controller._cart.is_empty()
    assert reset_weights == [337.0]


def test_sparse_esp32_weight_stream_detects_pickup_and_return_after_resampling() -> None:
    settings = SimpleNamespace(
        stable_window_size=5,
        stable_max_spread_g=6.0,
        min_significant_delta_g=25.0,
        max_delta_g=3000.0,
        detection_cooldown_seconds=0.0,
        min_noise_delta_g=8.0,
        max_match_quantity=1,
    )
    catalog = load_default_catalog()
    cart = TempCart()
    engine = StableWeightEngine(settings, catalog)
    engine.reset(initial_baseline_g=183.0)

    pickup = None
    for weight in [160.0, 90.0, 6.0, 0.0, 0.0, 0.0, 0.0, 0.0]:
        pickup = engine.process_weight(weight, cart) or pickup

    assert pickup is not None
    assert pickup.direction == "pickup"
    assert pickup.delta_g == -181.8
    # Weight alone is intentionally ambiguous for the three similar cartons;
    # AiWeightFusion replaces this preliminary match with the Ovaltine label.
    cart.add_item(catalog.get_by_sku("ovaltine"), 1)

    put_back = None
    for weight in [30.0, 90.0, 150.0, 195.0, 188.0, 184.0, 183.0, 183.0, 183.0, 183.0]:
        put_back = engine.process_weight(weight, cart) or put_back

    assert put_back is not None
    assert put_back.direction == "put_back"
    assert put_back.sku == "ovaltine"
