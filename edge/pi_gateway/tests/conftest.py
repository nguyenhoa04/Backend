from __future__ import annotations

import os
from dataclasses import replace
from typing import Any

import pytest

from gateway.config import Settings, load_settings
from gateway.product_catalog import ProductCatalog, load_default_catalog


def make_settings(**overrides: Any) -> Settings:
    # os.devnull keeps a developer's local edge/pi_gateway/.env out of the tests.
    base = load_settings(env_path=os.devnull)
    defaults = {
        "backend_base_url": "http://backend.test",
        "device_code": "PI-CAB-TEST",
        "device_key": "test-key",
        "cabinet_code": "CAB-TEST",
        "cabinet_id": "cab-1",
        "http_retry_count": 0,
        "http_retry_delay_seconds": 0.0,
        "stable_window_size": 3,
        "stable_max_spread_g": 2.0,
        "detection_cooldown_seconds": 0.0,
        "session_finalize_delay_seconds": 0.0,
        "log_level": "WARNING",
    }
    defaults.update(overrides)
    return replace(base, **defaults)


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def catalog() -> ProductCatalog:
    return load_default_catalog()


class FakeBridge:
    """Stands in for Esp32Bridge: records commands and replays queued UART lines."""

    def __init__(self, *, connected: bool = True, accept_commands: bool = True) -> None:
        self.connected = connected
        self.accept_commands = accept_commands
        self.commands: list[str] = []
        self.lines: list[str] = []

    def connect(self) -> bool:
        return self.connected

    def send_command(self, command: str) -> bool:
        self.commands.append(command)
        return self.accept_commands

    def read_lines(self, max_lines: int = 256, timeout: float = 0.0) -> list[str]:
        batch, self.lines = self.lines[:max_lines], self.lines[max_lines:]
        return batch

    def close(self) -> None:
        pass


class FakeBackend:
    """Stands in for BackendClient: records every call and returns canned results."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.finalize_calls: list[dict[str, Any]] = []
        self.hardware_status_pushes = 0
        self.weight_pushes = 0
        self.cart_pushes: list[dict[str, Any]] = []
        self.accept_events = True
        self.accept_finalize = True
        self.session_response: Any = None
        self.cancelled: list[tuple[str, str]] = []
        self.accept_cancel = True
        self.open_sessions: list[dict[str, Any]] = []

    def resolve_cabinet_id(self) -> str | None:
        return "cab-1"

    def create_session_from_qr(self, token: str):
        return self.session_response

    def send_device_event(self, *, event_type, session_id, payload_json=None, correlation_id=None) -> bool:
        self.events.append(
            {
                "event_type": event_type,
                "session_id": session_id,
                "payload_json": payload_json,
                "correlation_id": correlation_id,
            }
        )
        return self.accept_events

    def send_hardware_status(self, status) -> bool:
        self.hardware_status_pushes += 1
        return True

    def send_weight_telemetry(self, status) -> bool:
        self.weight_pushes += 1
        return True

    def send_temp_cart_snapshot(self, payload) -> bool:
        self.cart_pushes.append(payload)
        return True

    def finalize_cart(self, *, session_id, payload, idempotency_key):
        self.finalize_calls.append(
            {"session_id": session_id, "payload": payload, "idempotency_key": idempotency_key}
        )
        return {"message": "ok"} if self.accept_finalize else None

    def cancel_session(self, session_id, reason) -> bool:
        self.cancelled.append((session_id, reason))
        return self.accept_cancel

    def list_open_sessions(self):
        return list(self.open_sessions)

    def event_types(self) -> list[str]:
        return [event["event_type"] for event in self.events]
