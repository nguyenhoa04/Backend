import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("checkout_report", Path(__file__).parents[3] / "scripts/checkout_latency_report.py")
report = importlib.util.module_from_spec(spec); spec.loader.exec_module(report)


def test_checkout_latency_correlates_sessions_monotonic_and_missing_flutter():
    rows = list(report.parse([
        'CHECKOUT_STAGE session=s stage=door_closed_detected at_ms=1000 monotonic_ms=10',
        'CHECKOUT_RECORD {"session_id":"s","session_final_committed_at_unix_ms":900,"session_final_committed_at_monotonic_ms":40}',
        'CHECKOUT_RECORD {"session_id":"s","backend_final_received_at_unix_ms":1040,"backend_payment_committed_at_unix_ms":1050}',
        'CHECKOUT_RECORD {"session_id":"s","backend_final_received_at_unix_ms":9999}',
        'CHECKOUT_RECORD bad json',
    ]))
    result = report.summarize(rows)
    assert result["door_close_to_local_final"] == {"count": 1, "p50_ms": 30, "p95_ms": 30, "max_ms": 30}
    assert result["door_close_to_backend_receive"]["p50_ms"] == 40
    assert result["door_close_to_flutter_receipt"]["count"] == 0
    assert result["door_close_to_flutter_receipt"]["p95_ms"] is None


def test_checkout_percentiles_and_clock_skew():
    rows = [{"session_id": str(i), "door_closed_detected_at_unix_ms": 1000,
             "backend_final_received_at_unix_ms": 1000 + duration} for i, duration in enumerate([10, 20, 30, 100, -1])]
    assert report.summarize(rows)["door_close_to_backend_receive"] == {"count": 4, "p50_ms": 25, "p95_ms": 89.5, "max_ms": 100}


def test_monotonic_stages_across_gateway_restarts_are_not_comparable():
    rows = [{"session_id": "s", "edge_clock_id": "before-restart", "door_closed_detected_at_monotonic_ms": 100},
            {"session_id": "s", "edge_clock_id": "after-restart", "session_final_committed_at_monotonic_ms": 200}]
    assert report.summarize(rows)["door_close_to_local_final"]["count"] == 0
