from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


Point = tuple[float, float]


@dataclass(frozen=True)
class MotionTrackerConfig:
    """Normalized camera geometry and conservative tracking thresholds.

    Polygon coordinates use the Edge Impulse cropped/model frame, normalized to
    0..1. The gate may overlap the visible ROI; it always takes precedence.
    """

    visible_roi: tuple[Point, ...]
    gate_roi: tuple[Point, ...]
    pickup_min_vertical_travel: float = 0.08
    return_min_vertical_travel: float = 0.08
    max_match_distance: float = 0.22
    max_missed_seconds: float = 0.80
    min_track_observations: int = 3
    min_label_average_confidence: float = 0.75
    min_label_margin: float = 0.12
    return_gate_progress: float = 0.55
    duplicate_iou_threshold: float = 0.70

    @classmethod
    def from_json_file(cls, path: str) -> "MotionTrackerConfig":
        payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        return cls(
            visible_roi=_polygon(payload, "visible_roi"),
            gate_roi=_polygon(payload, "gate_roi"),
            pickup_min_vertical_travel=float(
                payload.get("pickup_min_vertical_travel", 0.08)
            ),
            return_min_vertical_travel=float(
                payload.get("return_min_vertical_travel", 0.08)
            ),
            max_match_distance=float(payload.get("max_match_distance", 0.22)),
            max_missed_seconds=float(payload.get("max_missed_seconds", 0.80)),
            min_track_observations=int(payload.get("min_track_observations", 3)),
            min_label_average_confidence=float(
                payload.get("min_label_average_confidence", 0.75)
            ),
            min_label_margin=float(payload.get("min_label_margin", 0.12)),
            return_gate_progress=float(payload.get("return_gate_progress", 0.55)),
            duplicate_iou_threshold=float(
                payload.get("duplicate_iou_threshold", 0.70)
            ),
        )


@dataclass(frozen=True)
class MotionDetection:
    label: str
    confidence: float
    bbox: dict[str, int]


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


@dataclass
class _Track:
    track_id: int
    bbox: dict[str, int]
    center: Point
    first_seen_at: float
    last_seen_at: float
    observations: int = 0
    label_scores: dict[str, float] = field(default_factory=dict)
    label_counts: dict[str, int] = field(default_factory=dict)
    seen_gate: bool = False
    seen_visible: bool = False
    gate_anchor_y: float | None = None
    visible_top_y: float | None = None
    return_pending: bool = False
    pickup_candidate: bool = False
    pickup_emitted: bool = False
    return_emitted: bool = False
    last_zone: str = "outside"

    def add_detection(
        self,
        detection: MotionDetection,
        *,
        center: Point,
        observed_at: float,
        zone: str,
    ) -> None:
        self.bbox = dict(detection.bbox)
        self.center = center
        self.last_seen_at = observed_at
        self.observations += 1
        self.label_scores[detection.label] = (
            self.label_scores.get(detection.label, 0.0) + detection.confidence
        )
        self.label_counts[detection.label] = self.label_counts.get(detection.label, 0) + 1
        self.last_zone = zone


class ProductMotionTracker:
    """Small single-camera tracker that emits crossing evidence, not cart writes."""

    def __init__(self, config: MotionTrackerConfig) -> None:
        self.config = config
        self._tracks: dict[int, _Track] = {}
        self._next_track_id = 1
        gate_ys = [point[1] for point in config.gate_roi]
        self._gate_min_y = min(gate_ys)
        self._gate_max_y = max(gate_ys)

    def reset(self) -> None:
        self._tracks.clear()

    def update(
        self,
        detections: list[MotionDetection],
        *,
        frame_width: int,
        frame_height: int,
        observed_at_monotonic: float,
    ) -> list[ProductMotionEvent]:
        if frame_width <= 0 or frame_height <= 0:
            return []

        normalized = self._normalize_and_deduplicate(
            detections, frame_width=frame_width, frame_height=frame_height
        )
        assignments = self._assign(normalized)
        matched_track_ids: set[int] = set()
        events: list[ProductMotionEvent] = []

        for detection, center, zone, track_id in assignments:
            if track_id is None:
                track_id = self._next_track_id
                self._next_track_id += 1
                self._tracks[track_id] = _Track(
                    track_id=track_id,
                    bbox=dict(detection.bbox),
                    center=center,
                    first_seen_at=observed_at_monotonic,
                    last_seen_at=observed_at_monotonic,
                )
            track = self._tracks[track_id]
            previous_zone = track.last_zone
            track.add_detection(
                detection,
                center=center,
                observed_at=observed_at_monotonic,
                zone=zone,
            )
            matched_track_ids.add(track_id)
            event = self._advance_track(track, previous_zone=previous_zone)
            if event is not None:
                events.append(event)

        expired = [
            track
            for track_id, track in self._tracks.items()
            if track_id not in matched_track_ids
            and observed_at_monotonic - track.last_seen_at > self.config.max_missed_seconds
        ]
        for track in expired:
            event = self._finish_track(track)
            if event is not None:
                events.append(event)
            self._tracks.pop(track.track_id, None)

        return events

    def overlay(self) -> dict[str, Any]:
        return {
            "visible_roi": [list(point) for point in self.config.visible_roi],
            "gate_roi": [list(point) for point in self.config.gate_roi],
            "tracks": [
                {
                    "track_id": track.track_id,
                    "bbox": dict(track.bbox),
                    "zone": track.last_zone,
                    "label": self._identity(track)[0],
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
            if zone == "outside":
                continue
            if any(
                _bbox_iou(detection.bbox, kept[0].bbox)
                >= self.config.duplicate_iou_threshold
                for kept in candidates
            ):
                continue
            candidates.append((detection, center, zone))
        return candidates

    def _assign(self, normalized):
        pairs: list[tuple[float, int, int]] = []
        for detection_index, (_, center, _) in enumerate(normalized):
            for track_id, track in self._tracks.items():
                distance = math.dist(center, track.center)
                if distance <= self.config.max_match_distance:
                    pairs.append((distance, detection_index, track_id))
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

    def _advance_track(self, track: _Track, *, previous_zone: str) -> ProductMotionEvent | None:
        _, center_y = track.center
        if track.last_zone == "gate":
            track.seen_gate = True
            if track.gate_anchor_y is None:
                track.gate_anchor_y = center_y
            else:
                track.gate_anchor_y = max(track.gate_anchor_y, center_y)

            if track.seen_visible and track.visible_top_y is not None:
                downward_travel = center_y - track.visible_top_y
                if downward_travel >= self.config.return_min_vertical_travel:
                    track.return_pending = True

        if track.last_zone == "visible":
            track.seen_visible = True
            if track.visible_top_y is None:
                track.visible_top_y = center_y
            else:
                track.visible_top_y = min(track.visible_top_y, center_y)

            if (
                track.seen_gate
                and track.gate_anchor_y is not None
                and track.gate_anchor_y - center_y
                >= self.config.pickup_min_vertical_travel
                and not track.pickup_emitted
            ):
                track.pickup_candidate = True
            if track.pickup_candidate and not track.pickup_emitted:
                event = self._event(track, direction="pickup", reason="gate_to_visible_up")
                if event.confirmed:
                    track.pickup_emitted = True
                    return event

        # Merely jittering on the gate boundary must not arm a return.
        if previous_zone == "outside" and track.last_zone == "gate":
            track.return_pending = False
        return None

    def _finish_track(self, track: _Track) -> ProductMotionEvent | None:
        if track.pickup_candidate and not track.pickup_emitted:
            track.pickup_emitted = True
            return self._event(track, direction="pickup", reason="unresolved_pickup_identity")
        if not track.return_pending or track.return_emitted or track.last_zone != "gate":
            return None
        gate_height = max(1e-6, self._gate_max_y - self._gate_min_y)
        progress = (track.center[1] - self._gate_min_y) / gate_height
        if progress < self.config.return_gate_progress:
            return None
        track.return_emitted = True
        return self._event(track, direction="put_back", reason="visible_to_gate_down_disappeared")

    def _event(self, track: _Track, *, direction: str, reason: str) -> ProductMotionEvent:
        label, confidence, identity_reason = self._identity(track)
        confirmed = label is not None
        return ProductMotionEvent(
            event_id=f"track-{track.track_id}:{direction}",
            direction=direction,
            track_id=track.track_id,
            label=label,
            confidence=confidence,
            observed_at_monotonic=track.last_seen_at,
            bounding_box=dict(track.bbox),
            confirmed=confirmed,
            reason=reason if confirmed else identity_reason,
        )

    def _identity(self, track: _Track) -> tuple[str | None, float, str]:
        if track.observations < self.config.min_track_observations:
            return None, 0.0, "insufficient_track_frames"
        ranked = sorted(
            (
                (
                    label,
                    score / max(1, track.label_counts[label]),
                    score,
                )
                for label, score in track.label_scores.items()
            ),
            key=lambda item: (item[2], item[1]),
            reverse=True,
        )
        if not ranked:
            return None, 0.0, "missing_track_label"
        label, average, total = ranked[0]
        runner_up_total = ranked[1][2] if len(ranked) > 1 else 0.0
        margin = (total - runner_up_total) / max(total, 1e-6)
        if average < self.config.min_label_average_confidence:
            return None, average, "low_track_confidence"
        if margin < self.config.min_label_margin:
            return None, average, "ambiguous_track_label"
        return label, average, "confirmed"

    def _zone(self, center: Point) -> str:
        if _point_in_polygon(center, self.config.gate_roi):
            return "gate"
        if _point_in_polygon(center, self.config.visible_roi):
            return "visible"
        return "outside"


def _polygon(payload: dict[str, Any], key: str) -> tuple[Point, ...]:
    raw = payload.get(key)
    if not isinstance(raw, list) or len(raw) < 3:
        raise ValueError(f"{key} must contain at least three normalized points")
    polygon = tuple((float(point[0]), float(point[1])) for point in raw)
    if any(x < 0 or x > 1 or y < 0 or y > 1 for x, y in polygon):
        raise ValueError(f"{key} points must be normalized to 0..1")
    return polygon


def _point_in_polygon(point: Point, polygon: tuple[Point, ...]) -> bool:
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
