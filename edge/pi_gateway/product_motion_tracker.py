from __future__ import annotations

import json
import logging
import math
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


Point = tuple[float, float]
Polygon = tuple[Point, ...]


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MotionTrackerConfig:
    shelf_rois: dict[str, Polygon] = field(default_factory=dict)
    transition_roi: Polygon = ()
    gate_roi: Polygon = ()
    product_zones: dict[str, tuple[str, str, Polygon]] = field(default_factory=dict)
    max_match_distance: float = 0.22
    min_match_iou: float = 0.02
    max_missed_seconds: float = 0.80
    min_track_observations: int = 3
    min_label_average_confidence: float = 0.75
    min_label_margin: float = 0.12
    label_vote_window: int = 12
    history_size: int = 24
    duplicate_iou_threshold: float = 0.70

    @classmethod
    def from_json_file(cls, path: str) -> "MotionTrackerConfig":
        payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        raw_shelves = payload.get("shelves", {})
        shelf_rois = {
            str(shelf_id): _polygon(raw["roi"], f"shelves.{shelf_id}.roi")
            for shelf_id, raw in raw_shelves.items()
        }
        product_zones: dict[str, tuple[str, str, Polygon]] = {}
        for shelf_id, raw in raw_shelves.items():
            for zone in raw.get("product_zones", []):
                product_zones[str(zone["zone_id"])] = (
                    str(shelf_id),
                    str(zone["sku_id"]),
                    _polygon(zone["polygon"], f"product_zones.{zone['zone_id']}"),
                )

        # Backward-compatible parsing only; new deployments should use shelves.
        if not shelf_rois and payload.get("visible_roi"):
            shelf_rois = {"shelf_1": _polygon(payload["visible_roi"], "visible_roi")}

        return cls(
            shelf_rois=shelf_rois,
            transition_roi=_polygon(payload.get("transition_roi", []), "transition_roi", required=False),
            gate_roi=_polygon(payload.get("gate_roi", []), "gate_roi"),
            product_zones=product_zones,
            max_match_distance=float(payload.get("max_match_distance", 0.22)),
            min_match_iou=float(payload.get("min_match_iou", 0.02)),
            max_missed_seconds=float(payload.get("max_missed_seconds", 0.80)),
            min_track_observations=int(payload.get("min_track_observations", 3)),
            min_label_average_confidence=float(payload.get("min_label_average_confidence", 0.75)),
            min_label_margin=float(payload.get("min_label_margin", 0.12)),
            label_vote_window=int(payload.get("label_vote_window", 12)),
            history_size=int(payload.get("history_size", 24)),
            duplicate_iou_threshold=float(payload.get("duplicate_iou_threshold", 0.70)),
        )


@dataclass(frozen=True)
class MotionDetection:
    label: str
    confidence: float
    bbox: dict[str, int]
    frame_seq: int = 0
    timestamp_monotonic: float = 0.0


@dataclass(frozen=True)
class ProductMotionEvent:
    event_id: str
    direction: str
    track_id: int
    label: str | None
    confidence: float
    observed_at_monotonic: float
    bounding_box: dict[str, int]
    confirmed: bool
    reason: str
    source_shelf: str | None = None
    destination_shelf: str | None = None
    trajectory: tuple[str, ...] = ()
    frame_seq: int = 0
    label_scores: dict[str, float] = field(default_factory=dict)
    source_product_zone: str | None = None
    destination_product_zone: str | None = None
    product_zone_expected_sku: str | None = None


@dataclass
class _Track:
    track_id: int
    bbox: dict[str, int]
    center: Point
    first_seen_at: float
    last_seen_at: float
    history_size: int
    label_vote_window: int
    first_frame_seq: int = 0
    last_frame_seq: int = 0
    observations: int = 0
    bbox_history: deque[dict[str, int]] = field(init=False)
    center_history: deque[Point] = field(init=False)
    zone_history: deque[str] = field(init=False)
    label_history: deque[tuple[str, float]] = field(init=False)
    current_zone: str = "outside"
    previous_zone: str = "outside"
    source_shelf: str | None = None
    destination_shelf: str | None = None
    source_product_zone: str | None = None
    destination_product_zone: str | None = None
    product_zone_expected_sku: str | None = None
    emitted_actions: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.bbox_history = deque(maxlen=self.history_size)
        self.center_history = deque(maxlen=self.history_size)
        self.zone_history = deque(maxlen=self.history_size)
        self.label_history = deque(maxlen=self.label_vote_window)

    def add_detection(
        self,
        detection: MotionDetection,
        *,
        center: Point,
        observed_at: float,
        frame_seq: int,
        zone: str,
        product_zone: tuple[str, str] | None,
    ) -> None:
        self.previous_zone = self.current_zone
        self.current_zone = zone
        self.bbox = dict(detection.bbox)
        self.center = center
        self.last_seen_at = observed_at
        self.last_frame_seq = frame_seq
        self.observations += 1
        self.bbox_history.append(dict(detection.bbox))
        self.center_history.append(center)
        self.label_history.append((detection.label, detection.confidence))
        if not self.zone_history or self.zone_history[-1] != zone:
            self.zone_history.append(zone)
        if zone.startswith("shelf_"):
            if self.source_shelf is None:
                self.source_shelf = zone
                if product_zone is not None:
                    self.source_product_zone = product_zone[0]
            self.destination_shelf = zone
            if product_zone is not None:
                self.destination_product_zone = product_zone[0]
                self.product_zone_expected_sku = product_zone[1]


class ProductMotionTracker:
    """Lightweight distance+IoU tracker that produces trajectory evidence only."""

    def __init__(self, config: MotionTrackerConfig) -> None:
        if not config.shelf_rois:
            raise ValueError("At least one shelf ROI is required")
        if not config.transition_roi:
            raise ValueError("transition_roi is required")
        if not config.gate_roi:
            raise ValueError("gate_roi is required")
        self.config = config
        self._tracks: dict[int, _Track] = {}
        self._next_track_id = 1

    @property
    def active_track_count(self) -> int:
        return len(self._tracks)

    def reset(self) -> None:
        self._tracks.clear()

    def update(
        self,
        detections: list[MotionDetection],
        *,
        frame_width: int,
        frame_height: int,
        observed_at_monotonic: float,
        frame_seq: int = 0,
    ) -> list[ProductMotionEvent]:
        if frame_width <= 0 or frame_height <= 0:
            return []

        normalized = self._normalize_and_deduplicate(
            detections, frame_width=frame_width, frame_height=frame_height
        )
        assignments = self._assign(normalized)
        matched_track_ids: set[int] = set()
        events: list[ProductMotionEvent] = []

        for detection, center, zone, product_zone, track_id in assignments:
            effective_frame_seq = detection.frame_seq or frame_seq
            effective_timestamp = detection.timestamp_monotonic or observed_at_monotonic
            if track_id is None:
                track_id = self._next_track_id
                self._next_track_id += 1
                self._tracks[track_id] = _Track(
                    track_id=track_id,
                    bbox=dict(detection.bbox),
                    center=center,
                    first_seen_at=effective_timestamp,
                    last_seen_at=effective_timestamp,
                    history_size=self.config.history_size,
                    label_vote_window=self.config.label_vote_window,
                    first_frame_seq=effective_frame_seq,
                    last_frame_seq=effective_frame_seq,
                )
                logger.info(
                    "TRACK created track_id=%d frame_seq=%d zone=%s",
                    track_id,
                    effective_frame_seq,
                    zone,
                )
            track = self._tracks[track_id]
            track.add_detection(
                detection,
                center=center,
                observed_at=effective_timestamp,
                frame_seq=effective_frame_seq,
                zone=zone,
                product_zone=product_zone,
            )
            matched_track_ids.add(track_id)
            event = self._candidate_for(track)
            if event is not None:
                events.append(event)

        expired_ids = [
            track_id
            for track_id, track in self._tracks.items()
            if track_id not in matched_track_ids
            and observed_at_monotonic - track.last_seen_at > self.config.max_missed_seconds
        ]
        for track_id in expired_ids:
            # Expiry is deliberately not an action signal.
            self._tracks.pop(track_id, None)

        return events

    def overlay(self) -> dict[str, Any]:
        return {
            "shelf_rois": {
                shelf_id: [list(point) for point in polygon]
                for shelf_id, polygon in self.config.shelf_rois.items()
            },
            "transition_roi": [list(point) for point in self.config.transition_roi],
            "gate_roi": [list(point) for point in self.config.gate_roi],
            "tracks": [
                {
                    "track_id": track.track_id,
                    "bbox": dict(track.bbox),
                    "zone": track.current_zone,
                    "label": self._identity(track)[0],
                    "trajectory": list(track.zone_history),
                }
                for track in self._tracks.values()
            ],
        }

    def _normalize_and_deduplicate(self, detections, *, frame_width, frame_height):
        candidates = []
        for detection in sorted(detections, key=lambda item: item.confidence, reverse=True):
            center = _bbox_center_normalized(
                detection.bbox, frame_width=frame_width, frame_height=frame_height
            )
            zone = self._zone(center)
            product_zone = self._product_zone(center, zone)
            if any(
                _bbox_iou(detection.bbox, kept[0].bbox)
                >= self.config.duplicate_iou_threshold
                for kept in candidates
            ):
                continue
            candidates.append((detection, center, zone, product_zone))
        return candidates

    def _assign(self, normalized):
        pairs: list[tuple[float, int, int]] = []
        for detection_index, (detection, center, _, _) in enumerate(normalized):
            for track_id, track in self._tracks.items():
                distance = math.dist(center, track.center)
                iou = _bbox_iou(detection.bbox, track.bbox)
                if distance <= self.config.max_match_distance or iou >= self.config.min_match_iou:
                    # IoU reduces cost while distance remains the primary signal.
                    pairs.append((distance - min(iou, 1.0) * 0.05, detection_index, track_id))
        pairs.sort()

        detection_to_track: dict[int, int] = {}
        used_tracks: set[int] = set()
        for _, detection_index, track_id in pairs:
            if detection_index in detection_to_track or track_id in used_tracks:
                continue
            detection_to_track[detection_index] = track_id
            used_tracks.add(track_id)
        return [
            (*candidate, detection_to_track.get(index))
            for index, candidate in enumerate(normalized)
        ]

    def _candidate_for(self, track: _Track) -> ProductMotionEvent | None:
        zones = tuple(track.zone_history)
        pickup_shelf = _matching_shelf_trajectory(zones, reverse=False)
        return_shelf = _matching_shelf_trajectory(zones, reverse=True)
        if pickup_shelf and "pickup" not in track.emitted_actions:
            track.emitted_actions.add("pickup")
            return self._event(
                track,
                direction="pickup",
                source_shelf=pickup_shelf,
                destination_shelf=None,
            )
        if return_shelf and "put_back" not in track.emitted_actions:
            track.emitted_actions.add("put_back")
            return self._event(
                track,
                direction="put_back",
                source_shelf=None,
                destination_shelf=return_shelf,
            )
        return None

    def _event(
        self,
        track: _Track,
        *,
        direction: str,
        source_shelf: str | None,
        destination_shelf: str | None,
    ) -> ProductMotionEvent:
        label, confidence, identity_reason, label_scores = self._identity(track)
        confirmed = label is not None
        logger.info(
            "TRACK label_vote track_id=%d stable_label=%s confidence=%.3f reason=%s scores=%s trajectory=%s",
            track.track_id,
            label,
            confidence,
            identity_reason,
            {key: round(value, 3) for key, value in label_scores.items()},
            list(track.zone_history),
        )
        return ProductMotionEvent(
            event_id=f"track-{track.track_id}:{direction}:{track.last_frame_seq}",
            direction=direction,
            track_id=track.track_id,
            label=label,
            confidence=confidence,
            observed_at_monotonic=track.last_seen_at,
            bounding_box=dict(track.bbox),
            confirmed=confirmed,
            reason="valid_zone_trajectory" if confirmed else identity_reason,
            source_shelf=source_shelf,
            destination_shelf=destination_shelf,
            trajectory=tuple(track.zone_history),
            frame_seq=track.last_frame_seq,
            label_scores=label_scores,
            source_product_zone=track.source_product_zone,
            destination_product_zone=track.destination_product_zone,
            product_zone_expected_sku=track.product_zone_expected_sku,
        )

    def _identity(self, track: _Track) -> tuple[str | None, float, str, dict[str, float]]:
        scores: dict[str, float] = {}
        counts: dict[str, int] = {}
        for label, confidence in track.label_history:
            scores[label] = scores.get(label, 0.0) + confidence
            counts[label] = counts.get(label, 0) + 1
        if track.observations < self.config.min_track_observations:
            return None, 0.0, "insufficient_track_frames", scores
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        if not ranked:
            return None, 0.0, "missing_track_label", scores
        label, total = ranked[0]
        average = total / max(1, counts[label])
        runner_up_total = ranked[1][1] if len(ranked) > 1 else 0.0
        margin = (total - runner_up_total) / max(total, 1e-6)
        if average < self.config.min_label_average_confidence:
            return None, average, "low_track_confidence", scores
        if margin < self.config.min_label_margin:
            return None, average, "ambiguous_track_label", scores
        return label, average, "confirmed", scores

    def _zone(self, center: Point) -> str:
        for shelf_id, polygon in self.config.shelf_rois.items():
            if _point_in_polygon(center, polygon):
                return shelf_id
        if _point_in_polygon(center, self.config.transition_roi):
            return "transition"
        if _point_in_polygon(center, self.config.gate_roi):
            return "gate"
        return "outside"

    def _product_zone(
        self, center: Point, shelf_id: str
    ) -> tuple[str, str] | None:
        if not shelf_id.startswith("shelf_"):
            return None
        for zone_id, (zone_shelf, sku_id, polygon) in self.config.product_zones.items():
            if zone_shelf == shelf_id and _point_in_polygon(center, polygon):
                return zone_id, sku_id
        return None


def _matching_shelf_trajectory(zones: tuple[str, ...], *, reverse: bool) -> str | None:
    shelves = {zone for zone in zones if zone.startswith("shelf_")}
    for shelf_id in shelves:
        required = (
            ("outside", "gate", "transition", shelf_id)
            if reverse
            else (shelf_id, "transition", "gate", "outside")
        )
        if _is_subsequence(required, zones):
            return shelf_id
    return None


def _is_subsequence(required: tuple[str, ...], observed: tuple[str, ...]) -> bool:
    position = 0
    for zone in observed:
        if zone == required[position]:
            position += 1
            if position == len(required):
                return True
    return False


def _polygon(payload: Any, key: str, *, required: bool = True) -> Polygon:
    if not payload and not required:
        return ()
    if not isinstance(payload, list) or len(payload) < 3:
        raise ValueError(f"{key} must contain at least three normalized points")
    polygon = tuple((float(point[0]), float(point[1])) for point in payload)
    if any(x < 0 or x > 1 or y < 0 or y > 1 for x, y in polygon):
        raise ValueError(f"{key} points must be normalized to 0..1")
    return polygon


def _point_in_polygon(point: Point, polygon: Polygon) -> bool:
    if not polygon:
        return False
    x, y = point
    inside = False
    j = len(polygon) - 1
    for i, (xi, yi) in enumerate(polygon):
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def _bbox_center_normalized(bbox, *, frame_width: int, frame_height: int) -> Point:
    return (
        (float(bbox["x"]) + float(bbox["width"]) / 2.0) / frame_width,
        (float(bbox["y"]) + float(bbox["height"]) / 2.0) / frame_height,
    )


def _bbox_iou(left: dict[str, int], right: dict[str, int]) -> float:
    left_x2 = left["x"] + left["width"]
    left_y2 = left["y"] + left["height"]
    right_x2 = right["x"] + right["width"]
    right_y2 = right["y"] + right["height"]
    intersection_w = max(0, min(left_x2, right_x2) - max(left["x"], right["x"]))
    intersection_h = max(0, min(left_y2, right_y2) - max(left["y"], right["y"]))
    intersection = intersection_w * intersection_h
    union = left["width"] * left["height"] + right["width"] * right["height"] - intersection
    return intersection / union if union > 0 else 0.0
