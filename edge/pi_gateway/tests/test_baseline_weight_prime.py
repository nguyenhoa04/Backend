from dataclasses import replace
from concurrent.futures import Future

import pytest

from config import load_settings
from edge.pi_gateway.tests.test_demo_baseline_startup import build_controller, fresh_snapshot_polls, quiet_polls
from models import WeightReading
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


@pytest.mark.parametrize("active_shelves", [("shelf_1",), ("shelf_1", "shelf_2"), ("shelf_2",)])
def test_idle_shelves_prime_and_unlock_from_real_repeated_snapshots(tmp_path, monkeypatch, caplog, active_shelves):
    caplog.set_level("INFO")
    h = build_controller(tmp_path, monkeypatch, active_shelves=active_shelves)
    h.auto_snapshots[0] = True
    h.controller._pending_unlock_result = h.session
    h.controller.poll_once()
    assert h.commands == ["WEIGHT_SNAPSHOT"]
    fresh_snapshot_polls(h, 1)
    assert all(not h.detector.is_stable(shelf) for shelf in active_shelves)
    assert h.jobs == []
    # Cached local repetition cannot replace the four remaining UART samples.
    h.auto_snapshots[0] = False
    h.lines.clear()
    quiet_polls(h, 4)
    assert h.jobs == []
    assert all(len(h.detector._states[shelf].samples) == 1 for shelf in active_shelves)
    h.auto_snapshots[0] = True
    fresh_snapshot_polls(h, 5)
    assert h.vision.state.baseline_valid
    assert h.commands[-1] == "UNLOCK"
    assert h.jobs == [(shelf, "baseline", 3) for shelf in active_shelves]
    attempts = h.commands.count("WEIGHT_SNAPSHOT")
    quiet_polls(h, 30)
    assert h.commands.count("WEIGHT_SNAPSHOT") == attempts
    assert h.processor.cart.total_quantity == h.processor.cart.uncertain_events == 0
    assert h.ledger.list_session(h.session.session_id) == []
    assert "WEIGHT_ONSET onset=" not in caplog.text
    for shelf in active_shelves:
        assert f"BASELINE_WEIGHT_READY shelf={shelf}" in caplog.text
        assert f"BASELINE_AUTO_TRIGGERED session=demo-session shelf={shelf}" in caplog.text


def test_missing_second_shelf_times_out_without_unlock_or_commerce(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    h = build_controller(tmp_path, monkeypatch, active_shelves=("shelf_1", "shelf_2"))
    h.snapshot_weights.pop("shelf_2")
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h, 19)
    assert h.detector.is_stable("shelf_1")
    assert not h.detector.is_stable("shelf_2")
    assert h.jobs == [] and "UNLOCK" not in h.commands
    assert h.controller.hardware_status.sync_state == "baseline_weight_blocked"
    assert "BASELINE_WEIGHT_PRIME_TIMEOUT session=demo-session missing_or_unstable=['shelf_2']" in caplog.text
    attempts = len(h.commands)
    assert attempts <= 20
    # Late samples cannot silently revive a timed-out readiness phase.
    h.snapshot_weights["shelf_2"] = 239
    for _ in range(6):
        h.clock[0] += .16
        h.controller._handle_weight(239, shelf_id="shelf_2")
        h.controller.poll_once()
    assert len(h.commands) == attempts
    assert "UNLOCK" not in h.commands and h.jobs == []
    assert h.processor.cart.uncertain_events == h.processor.cart.total_quantity == 0
    assert h.ledger.list_session(h.session.session_id) == []
    assert "WEIGHT_ONSET onset=" not in caplog.text


def test_stale_pre_session_stability_and_status_cannot_pass_prime(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch, active_shelves=("shelf_1", "shelf_2"))
    for shelf, weight in h.snapshot_weights.items():
        for _ in range(5):
            h.controller._handle_weight(weight, shelf_id=shelf)
    assert all(h.detector.is_stable(shelf) for shelf in h.snapshot_weights)
    h.controller._start_session_from_pending(h.session)
    assert h.detector._states == {}
    h.controller._apply_status_payload({"weight": "1050"})
    for shelf, weight in h.snapshot_weights.items():
        for _ in range(5):
            h.controller._handle_weight(weight, shelf_id=shelf, timestamp_monotonic=99)
    quiet_polls(h, 5)
    assert h.detector._states == {}
    assert not h.controller._all_shelves_stable() and h.jobs == []
    h.auto_snapshots[0] = True
    fresh_snapshot_polls(h, 6)
    assert h.vision.state.baseline_valid and h.commands[-1] == "UNLOCK"


def test_unstable_fresh_values_never_create_onset_or_fusion(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    h = build_controller(tmp_path, monkeypatch)
    h.controller._start_session_from_pending(h.session)
    for index in range(30):
        h.clock[0] += .11
        h.lines.append(f"SHELF_1: TOTAL={1050 if index % 2 else 850}")
        h.controller.poll_once()
    assert not h.detector.is_stable("shelf_1")
    assert h.controller.hardware_status.sync_state == "baseline_weight_blocked"
    assert "UNLOCK" not in h.commands and h.jobs == []
    assert "WEIGHT_ONSET onset=" not in caplog.text
    assert "WEIGHT_EVENT id=" not in caplog.text
    assert h.ledger.list_session(h.session.session_id) == []


def test_interval_has_no_command_flood_and_failed_write_is_bounded(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch)
    calls = []
    def failed(command, **kwargs):
        calls.append((command, h.clock[0], kwargs))
        return False
    h.bridge.send_command = failed
    h.controller._start_session_from_pending(h.session)
    for _ in range(700):
        h.clock[0] += .005
        h.controller.poll_once()
    assert 1 < len(calls) <= 20
    assert all(command == "WEIGHT_SNAPSHOT" and kwargs == {"wait_on_failure": False}
               for command, _, kwargs in calls)
    assert all(after[1] - before[1] >= .15 - 1e-9 for before, after in zip(calls, calls[1:]))
    assert h.controller.hardware_status.sync_state == "baseline_weight_blocked"


def test_baseline_only_detector_uses_full_window_without_interactions():
    detector = WeightEventDetector(WeightEventDetectorConfig(stable_window_size=5))
    for plateau in (1050, 850, 1200):
        for sample in range(5):
            assert detector.process(WeightReading("shelf_1", plateau, sample), baseline_only=True) is None
            assert detector.active_onset("shelf_1") is None
        assert detector.is_stable("shelf_1")
        assert detector.reference_weight("shelf_1") == plateau
    assert detector._states["shelf_1"].event_sequence == 0


def test_normal_onset_and_speculative_ai_resume_after_valid_baseline(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch)
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h)
    h.detected[0]["milo_180ml"] -= 1
    h.clock[0] += .01
    h.controller._handle_weight(860, shelf_id="shelf_1")
    onset = h.detector.active_onset("shelf_1")
    assert onset is not None
    assert h.vision._speculative_jobs["shelf_1"].onset_id == onset.onset_id
    assert h.jobs[-1] == ("shelf_1", "interaction", 1)
    assert h.ledger.list_session(h.session.session_id) == []


@pytest.mark.parametrize("baseline_valid", [True, False])
def test_manual_unlock_cannot_bypass_late_baseline_after_weight_timeout(tmp_path, monkeypatch, baseline_valid):
    h = build_controller(tmp_path, monkeypatch, valid=baseline_valid)
    futures = []
    submit = h.vision._worker.submit
    def delayed(shelf, **kwargs):
        completed = submit(shelf, **kwargs)
        pending = Future()
        futures.append((pending, completed.result()))
        return pending
    h.vision._worker.submit = delayed
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h)
    assert h.vision.state.status == "baseline_pending"
    h.clock[0] += 3
    h.controller._handle_weight(850, shelf_id="shelf_1")
    for future, result in futures:
        future.set_result(result)
    h.controller._advance_vision_workflow()
    assert h.vision.state.baseline_valid == baseline_valid
    assert h.controller.hardware_status.sync_state == "baseline_weight_blocked"
    assert h.controller.request_unlock() is False
    assert "UNLOCK" not in h.commands
    assert h.processor.cart.uncertain_events == 0


def test_authorized_restart_restarts_prime_without_reusing_partial_samples(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch)
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h, 2)
    assert not h.vision.state.baseline_valid
    recovered = build_controller(tmp_path, monkeypatch)
    recovered.auto_snapshots[0] = True
    recovered.controller._start_session_from_pending(recovered.session)
    assert recovered.commands == ["WEIGHT_SNAPSHOT"]
    fresh_snapshot_polls(recovered, 4)
    assert recovered.jobs == []
    fresh_snapshot_polls(recovered, 1)
    assert recovered.vision.state.baseline_valid and recovered.commands[-1] == "UNLOCK"


def test_shopping_recovery_keeps_durable_baseline_without_priming_again(tmp_path, monkeypatch):
    h = build_controller(tmp_path, monkeypatch)
    h.auto_snapshots[0] = True
    h.controller._start_session_from_pending(h.session)
    fresh_snapshot_polls(h)
    recovered = build_controller(tmp_path, monkeypatch)
    recovered.backend.get_active_session.return_value = replace(recovered.session, status="shopping")
    recovered.controller._recover_active_session()
    assert recovered.vision.state.baseline_valid
    assert recovered.vision.state.baseline["shelf_1"].counts == h.vision.state.baseline["shelf_1"].counts
    assert recovered.controller._pending_baseline_unlock is None
    assert recovered.controller._baseline_weight_prime is None
    assert recovered.commands == [] and recovered.jobs == []


@pytest.mark.parametrize("name", ["BASELINE_WEIGHT_SNAPSHOT_INTERVAL_MS", "BASELINE_WEIGHT_PRIME_TIMEOUT_MS"])
@pytest.mark.parametrize("value", ["0", "-1"])
def test_invalid_prime_settings_rejected(tmp_path, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match="must be positive"):
        load_settings(str(tmp_path / "absent.env"))


def test_prime_settings_defaults_and_env(tmp_path, monkeypatch):
    settings = load_settings(str(tmp_path / "absent.env"))
    assert settings.baseline_weight_snapshot_interval_ms == 150
    assert settings.baseline_weight_prime_timeout_ms == 3000
    monkeypatch.setenv("BASELINE_WEIGHT_SNAPSHOT_INTERVAL_MS", "200")
    monkeypatch.setenv("BASELINE_WEIGHT_PRIME_TIMEOUT_MS", "5000")
    settings = load_settings(str(tmp_path / "absent.env"))
    assert settings.baseline_weight_snapshot_interval_ms == 200
    assert settings.baseline_weight_prime_timeout_ms == 5000
