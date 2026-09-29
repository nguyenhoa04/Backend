#!/usr/bin/env python3
"""Benchmark an Edge Impulse .eim model on the Raspberry Pi, the same way the gateway runs it.

Reports per-stage latency (frame age, preprocess, DSP, inference, total) as p50/p95 and FPS,
plus CPU temperature / throttling, which is the usual reason a Pi stops being real-time.

Usage (on the Pi, from edge/pi_gateway with requirements-vision.txt installed):
  python ../tools/bench_eim.py --model models/drink_v2.eim --camera 0
  python ../tools/bench_eim.py --model models/drink_v2.eim --image shelf.jpg --frames 100
  python ../tools/bench_eim.py --model models/drink_v2.eim --synthetic --compare-preprocess
"""

from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pi_gateway"))

from gateway.vision import EimClassifier, LatestFrameCamera, VisionService, pack_rgb_features, resize_for_model  # noqa: E402


class StillSource:
    """Feeds the same image as a new frame every time (isolates model cost from camera cost)."""

    def __init__(self, image) -> None:
        self._image = image
        self._index = 0

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def read_latest(self):
        self._index += 1
        return self._image, time.monotonic(), self._index


def load_image(args):
    import numpy as np

    if args.synthetic:
        return np.random.default_rng(0).integers(0, 256, (args.height, args.width, 3), dtype=np.uint8)
    import cv2

    bgr = cv2.imread(args.image)
    if bgr is None:
        sys.exit(f"Cannot read image {args.image}")
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def pi_health() -> str:
    parts = []
    try:
        temp = int(pathlib.Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        parts.append(f"cpu_temp={temp:.1f}C")
    except OSError:
        pass
    try:
        throttled = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2).stdout.strip()
        parts.append(throttled)  # throttled=0x0 means no throttling / under-voltage
    except (OSError, subprocess.SubprocessError):
        pass
    return " ".join(parts) or "n/a (not a Raspberry Pi?)"


def compare_preprocess(classifier: EimClassifier, image, rounds: int = 50) -> None:
    runner = classifier._runner
    sdk = getattr(runner, "get_features_from_image_auto_studio_settings", None) or runner.get_features_from_image

    import numpy as np

    # Both variants end with the copy into the model's float32 input buffer, as classify() does.
    buffer = np.empty(classifier._width * classifier._height, dtype=np.float32)

    def sdk_path():
        features, _resized = sdk(image)
        buffer[:] = features

    def fast_path():
        buffer[:] = pack_rgb_features(
            resize_for_model(image, classifier._width, classifier._height, classifier._resize_mode)
        )

    for name, fn in (("sdk (python list)", sdk_path), ("fast (numpy)", fast_path)):
        for _ in range(3):
            fn()
        started = time.perf_counter()
        for _ in range(rounds):
            fn()
        print(f"  preprocess {name:18s} {(time.perf_counter() - started) / rounds * 1000:7.2f} ms/frame")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--camera", type=int)
    source.add_argument("--image")
    source.add_argument("--synthetic", action="store_true")
    parser.add_argument("--width", type=int, default=640, help="camera / synthetic frame width")
    parser.add_argument("--height", type=int, default=480, help="camera / synthetic frame height")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--min-score", type=float, default=0.5)
    parser.add_argument("--compare-preprocess", action="store_true")
    args = parser.parse_args()

    classifier = EimClassifier(args.model)
    if args.camera is not None:
        frames = LatestFrameCamera(args.camera, args.width, args.height)
    else:
        frames = StillSource(load_image(args))

    service = VisionService(classifier, frames, min_score=args.min_score, stats_log_every=0)
    classifier.start()
    frames.start()
    print(f"model: {args.model}")
    print(f"labels: {classifier.labels} | input {classifier._width}x{classifier._height} | resize={classifier._resize_mode}")
    print(f"shared-memory fast path: {classifier.uses_fast_path}")
    print(f"health before: {pi_health()}")

    try:
        if args.compare_preprocess and not args.camera:
            compare_preprocess(classifier, frames.read_latest()[0])

        last = -1
        done = 0
        while done < args.warmup + args.frames:
            index = service.process_once(last)
            if index == last:
                time.sleep(0.002)
                continue
            last = index
            done += 1
            if done == args.warmup:
                service._timings.clear()  # drop warm-up frames from the stats
                service._finished_at.clear()
    finally:
        frames.stop()
        classifier.stop()

    stats = service.stats()
    print(f"health after:  {pi_health()}")
    print(f"frames: {int(stats['frames'])} | fps: {stats['fps']}")
    for stage in ("frame_age", "preprocess", "dsp", "inference", "total"):
        print(f"  {stage:10s} p50 {stats[f'{stage}_p50_ms']:8.1f} ms   p95 {stats[f'{stage}_p95_ms']:8.1f} ms")
    latest = service.latest()
    if latest:
        print(f"last frame counts: {latest.counts}")


if __name__ == "__main__":
    main()
