import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location('latency_report', Path(__file__).parents[3] / 'scripts/cart_latency_report.py')
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


def test_monotonic_durations_clock_steps_missing_data_and_percentiles():
    records = []
    for index, duration in enumerate([10, 20, 30, 100]):
        records.append({'onset_id': str(index), 'weight_onset_at_unix_ms': 1000,
                        'weight_settled_at_unix_ms': 900, 'weight_onset_at_monotonic_ms': 10,
                        'weight_settled_at_monotonic_ms': 10 + duration, 'inference_ms': duration})
    values = report.summarize(records)
    assert values['onset_to_settled'] == {'count': 4, 'p50_ms': 25, 'p95_ms': 89.5, 'max_ms': 100, 'negative_excluded': 0}
    assert values['onset_to_websocket']['count'] == 0
    assert values['ai_inference']['count'] == 4


def test_out_of_order_logs_bundle_children_and_duplicate_trace():
    records = report.parse([
        'LATENCY_RECORD {"event_id":"child-a", "onset_id":"o", "websocket_broadcast_at_unix_ms":150}',
        'LATENCY_RECORD {"event_id":"child-b", "onset_id":"o", "websocket_broadcast_at_unix_ms":160}',
        'LATENCY_RECORD {"event_id":"child-b", "onset_id":"o", "websocket_broadcast_at_unix_ms":999, "duplicate":true}',
        'LATENCY_STAGE event=child-a onset=o stage=fusion_confirmed at_ms=140 monotonic_ms=10',
        'LATENCY_STAGE onset=o stage=weight_onset at_ms=100 monotonic_ms=1',
    ])
    values = report.summarize(records)
    assert values['onset_to_websocket']['count'] == 1
    assert values['onset_to_websocket']['max_ms'] == 60
    assert values['onset_to_fusion']['max_ms'] == 9


def test_negative_cross_process_clock_skew_is_excluded():
    values = report.summarize([{'event_id': 'e', 'http_send_started_at_unix_ms': 200, 'backend_received_at_unix_ms': 100}])
    assert values['http_to_backend_receive']['count'] == 0
    assert values['http_to_backend_receive']['negative_excluded'] == 1


def test_bundle_hop_pairs_last_request_while_fusion_send_uses_first_child():
    records = report.parse([
        'LATENCY_STAGE event=a onset=o stage=fusion_confirmed at_ms=100 monotonic_ms=10',
        'LATENCY_STAGE event=a onset=o stage=http_send_started at_ms=110 monotonic_ms=20',
        'LATENCY_RECORD {"event_id":"b","onset_id":"o","http_send_started_at_unix_ms":150,"backend_received_at_unix_ms":153,"backend_cart_committed_at_unix_ms":160,"websocket_broadcast_at_unix_ms":162}',
    ])
    values = report.summarize(records)
    assert values['fusion_to_http_send']['p50_ms'] == 10
    assert values['http_to_backend_receive']['p50_ms'] == 3
    assert values['backend_receive_to_cart_commit']['p50_ms'] == 7
    assert values['backend_commit_to_websocket']['p50_ms'] == 2
