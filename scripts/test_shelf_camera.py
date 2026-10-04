#!/usr/bin/env python3
"""Save a production shelf RGB frame, without starting inference or commerce."""
from __future__ import annotations

import argparse
from dataclasses import replace
import logging
import math
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
# The gateway uses flat imports; make them available without depending on cwd.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "edge/pi_gateway"))


def build_camera_manager(settings):
    # Reuse the actual production factory, not another camera implementation.
    # Importing it does not instantiate/start an EIM runner or call app.main().
    from edge.pi_gateway.app import build_camera_manager as production_factory

    return production_factory(settings)


def capture_shelf(settings, shelf_id, output, *, warmup_seconds=2.0, timeout_seconds=5.0):
    import numpy as np
    from PIL import Image

    if shelf_id not in settings.active_shelves:
        raise ValueError(f"{shelf_id} is not configured in ACTIVE_SHELVES")
    if not math.isfinite(warmup_seconds) or warmup_seconds < 0:
        raise ValueError("Warm-up seconds must be finite and nonnegative")
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("Timeout seconds must be finite and positive")
    output = Path(output).expanduser().resolve()
    if output.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
        raise ValueError("Output must be .jpg, .jpeg or .png")
    # Open only the requested ACTIVE shelf; do not capture the other camera.
    cameras = build_camera_manager(replace(settings, active_shelves=(shelf_id,)))
    try:
        cameras.start()
        logging.info("CAMERA_TEST_WARMUP shelf=%s seconds=%g", shelf_id, warmup_seconds)
        # Bounded diagnostic-only warm-up; production captures continuously
        # from gateway startup and does not sleep for each shopping interaction.
        time.sleep(warmup_seconds)
        sequence = cameras.latest_sequence(shelf_id)
        frame = cameras.latest_after(shelf_id, sequence, timeout_seconds=timeout_seconds)
        if frame is None:
            raise RuntimeError(f"No fresh frame from {shelf_id} after camera warm-up")
        image = frame.image
        if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
                or image.ndim != 3 or image.shape[2] != 3
                or image.shape[0] == 0 or image.shape[1] == 0):
            raise ValueError("Production camera must publish a nonempty uint8 HxWx3 RGB frame")
        # PIL interprets HxWx3 uint8 as RGB. No cv2.imwrite (BGR), channel swap,
        # resize, letterbox, color enhancement or EIM execution here.
        rgb = Image.fromarray(np.ascontiguousarray(image))
        output.parent.mkdir(parents=True, exist_ok=True)
        save_options = {"quality": 95, "subsampling": 0} if output.suffix.lower() != ".png" else {}
        rgb.save(output, **save_options)
        print(f"CAMERA_TEST shelf={shelf_id} shape={image.shape} dtype={image.dtype} "
              f"color_space=RGB output={output}")
        return frame
    finally:
        cameras.stop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shelf", required=True, choices=("shelf_1", "shelf_2"))
    parser.add_argument("--output", required=True, help="RGB JPEG or lossless PNG; accepts ~")
    parser.add_argument("--env", help="Gateway .env path; defaults to edge/pi_gateway/.env")
    parser.add_argument("--warmup-seconds", type=float, default=2.0,
                        help="Diagnostic-only AE/AWB warm-up (default: 2 seconds)")
    parser.add_argument("--timeout-seconds", type=float, default=5.0)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from config import load_settings

    try:
        capture_shelf(load_settings(args.env), args.shelf, args.output,
                      warmup_seconds=args.warmup_seconds, timeout_seconds=args.timeout_seconds)
    except Exception:
        logging.exception("CAMERA_TEST_FAILED shelf=%s", args.shelf)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
