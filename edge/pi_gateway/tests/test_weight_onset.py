from dataclasses import replace
import time

import pytest

from models import EventAction, FusionStatus, WeightReading
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig
from edge.pi_gateway.tests.test_interaction_bundles import Harness, MILO, PEPSI, inventory


def detector(timeout=1000):
    value = WeightEventDetector(WeightEventDetectorConfig(
        stable_window_size=2, settling_time_ms=100, cooldown_ms=0, onset_timeout_ms=timeout))
    value.reset({'shelf_1': 2000, 'shelf_2': 2000})
    return value


@pytest.mark.parametrize('shelf', ['shelf_1', 'shelf_2'])
@pytest.mark.parametrize('delta,action', [(-190, EventAction.PICKUP), (190, EventAction.RETURN)])
def test_onset_once_and_settled_identity(shelf, delta, action):
    value = detector()
    reading = WeightReading(shelf, 2000 + delta, 10)
    onset = value.observe_onset(reading)
    assert onset.direction == action
    for offset in (0, .01, .05):
        assert value.observe_onset(replace(reading, timestamp_monotonic=10 + offset)).onset_id == onset.onset_id
        assert value.process(replace(reading, timestamp_monotonic=10 + offset)) is None
    settled = value.process(replace(reading, timestamp_monotonic=10.2))
    assert settled.onset_id == onset.onset_id
    assert settled.direction == action
    assert settled.weight_event_id == settled.event_id
    assert settled.settled_at == 10.2
    assert value.process(replace(reading, timestamp_monotonic=10.3)) is None


@pytest.mark.parametrize('weight', [2000, 2005, 1994, float('nan'), float('inf')])
def test_no_onset_for_noise_or_invalid_telemetry(weight):
    assert detector().observe_onset(WeightReading('shelf_1', weight, 10)) is None


def test_transient_neutral_raw_reading_does_not_create_another_onset():
    value = detector()
    onset = value.observe_onset(WeightReading('shelf_1', 1810, 10))
    # Median still near reference while the very first moved sample arrives.
    value.process(WeightReading('shelf_1', 2000, 9.9))
    value.process(WeightReading('shelf_1', 1810, 10))
    assert value.observe_onset(WeightReading('shelf_1', 1808, 10.1)).onset_id == onset.onset_id


def test_weight_timeout_is_bounded_unresolved_without_guessed_sku(tmp_path):
    value = detector()
    onset = value.observe_onset(WeightReading('shelf_2', 1810, 10))
    assert value.expire_onsets(10.99) == []
    assert value.expire_onsets(11) == [onset]
    assert value.expire_onsets(12) == []
    assert value.observe_onset(WeightReading('shelf_2', 1810, 12)) is None
    h = Harness(tmp_path)
    result, = h.processor.handle_weight_timeout(onset)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence['reason'] == 'WEIGHT_TIMEOUT'
    assert result.sku_id is None and result.weight_delta_g is None
    assert h.processor.cart.is_empty() and h.processor.cart.uncertain_events == 1
    assert h.processor.handle_weight_timeout(onset) == []
    assert h.processor.start_session('session-1').uncertain_events == 1
    # Stable timeout recovery rebases the physical reference without commerce.
    assert value.process(WeightReading('shelf_2', 1810, 12)) is None
    assert value.process(WeightReading('shelf_2', 1810, 12.1)) is None
    assert value.reference_weight('shelf_2') == 1810


def test_onset_that_returns_to_reference_is_discarded():
    value = detector()
    value.observe_onset(WeightReading('shelf_2', 1810, 10))
    value.observe_onset(WeightReading('shelf_2', 2000, 10.9))
    assert value.expire_onsets(11) == []


def test_wrong_onset_rejected_even_when_all_other_evidence_matches(tmp_path):
    h = Harness(tmp_path)
    weight = replace(h.submit(-190), onset_id='physical-a')
    # Use pure validation so this does not seed a second pending weight.
    candidate = h.vision._candidate_from_inventory(weight, h.vision.state.current['shelf_2'],
                                                   inventory('shelf_2', {MILO: 3, PEPSI: 2}))
    assert h.fusion.fuse_bundle(candidate, weight)[0].status == FusionStatus.CONFIRMED
    wrong = replace(candidate, onset_id='physical-b')
    result, = h.fusion.fuse_bundle(wrong, weight)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence['reason'] == 'onset_identity_conflict'
    h.fusion.reset_pending()
    assert h.fusion.ingest_weight(weight) == []
    assert h.fusion.ingest_vision(wrong) == []


def test_ai_timeout_unresolved_and_late_result_cannot_mutate_cart(tmp_path):
    h = Harness(tmp_path)
    weight = h.submit(-190)
    h.vision._interaction_jobs[0].event = replace(weight, timestamp_monotonic=time.monotonic() - 3)
    candidate, = h.vision.poll_interactions()
    result, = h.fusion.fuse_bundle(candidate, replace(weight, timestamp_monotonic=candidate.timestamp_monotonic))
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence['reason'] == 'AI_TIMEOUT'
    h.processor.commit_reconciliation([result])
    assert h.processor.cart.is_empty()
    assert h.vision.poll_interactions() == []


def test_speculative_result_with_wrong_onset_is_never_reused(tmp_path):
    h = Harness(tmp_path)
    value = detector()
    reading = WeightReading('shelf_2', 1810, time.monotonic())
    onset = value.observe_onset(reading)
    h.vision.observe_weight_change(reading, onset=onset, reference_weight_g=2000,
                                  minimum_delta_g=20, maximum_delta_g=3000, spread_g=6)
    first = h.worker.jobs[-1][3]
    first.set_result(inventory('shelf_2', {MILO: 3, PEPSI: 2}))
    from models import WeightEvent
    event = WeightEvent('wrong-attempt', 'shelf_2', 2000, 1810, -190, time.monotonic(), 5, onset_id='another-onset')
    h.vision.submit_weight_event(event)
    assert len(h.worker.jobs) == 2
    assert h.vision._interaction_jobs[0].future is not first
    assert h.processor.cart.is_empty()


@pytest.mark.parametrize('offset', [-5000, 5000])
def test_onset_identity_does_not_bypass_actual_capture_age(tmp_path, offset):
    h = Harness(tmp_path)
    weight = replace(h.submit(-190), onset_id='same')
    candidate = h.vision._candidate_from_inventory(weight, h.vision.state.current['shelf_2'],
                                                   inventory('shelf_2', {MILO: 3, PEPSI: 2}))
    candidate = replace(candidate, evidence={**candidate.evidence,
                                           'vision_captured_at_unix_ms': weight.created_at_unix_ms + offset})
    result, = h.fusion.fuse_bundle(candidate, weight)
    assert result.status == FusionStatus.UNRESOLVED
    assert result.evidence['reason'] == 'outside_fusion_time_window'


def test_threshold_chatter_does_not_resubmit_same_onset_ai(tmp_path):
    h = Harness(tmp_path)
    value = detector()
    onset_id = None
    now = time.monotonic()
    for index, weight in enumerate([1810, 1990, 1810, 1990, 1810]):
        reading = WeightReading('shelf_2', weight, now + index * .01)
        onset = value.observe_onset(reading)
        onset_id = onset_id or onset.onset_id
        assert onset.onset_id == onset_id
        h.vision.observe_weight_change(reading, onset=onset, reference_weight_g=2000,
                                      minimum_delta_g=20, maximum_delta_g=3000, spread_g=6)
        assert value.process(reading) is None
    assert len(h.worker.jobs) == 1
    assert h.vision._speculative_jobs['shelf_2'].compatible is False


def test_new_attempt_after_discard_starts_ai_immediately(tmp_path):
    h = Harness(tmp_path)
    value = detector()
    reading = WeightReading('shelf_2', 1810, time.monotonic())
    first = value.observe_onset(reading)
    h.vision.observe_weight_change(reading, onset=first, reference_weight_g=2000,
                                  minimum_delta_g=20, maximum_delta_g=3000, spread_g=6)
    # A new detector attempt must retire any stale coordinator job.
    second = replace(first, onset_id='next-physical-attempt')
    h.vision.observe_weight_change(reading, onset=second, reference_weight_g=2000,
                                  minimum_delta_g=20, maximum_delta_g=3000, spread_g=6)
    assert len(h.worker.jobs) == 2
    assert h.vision._speculative_jobs['shelf_2'].onset_id == second.onset_id
    assert h.processor.cart.is_empty()


def test_stable_window_with_active_onset_cannot_start_final_capture(tmp_path):
    from session_controller import SessionController
    h = Harness(tmp_path)
    value = detector()
    now = time.monotonic()
    value.process(WeightReading('shelf_2', 1810, now))
    value.process(WeightReading('shelf_2', 1810, now + .01))
    controller = SessionController.__new__(SessionController)
    controller._weight_event_detector = value
    controller._shelf_vision = h.vision
    assert value.is_stable('shelf_2')
    assert not controller._all_shelves_stable()
    assert value.process(WeightReading('shelf_2', 1810, now + .2)) is not None
    assert controller._all_shelves_stable()
