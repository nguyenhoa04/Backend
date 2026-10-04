from __future__ import annotations

import logging
import sys
from typing import Any


logger = logging.getLogger(__name__)

PICAMERA2_SETUP_MESSAGE = (
    "Picamera2 is not available in the gateway Python environment. "
    "On Raspberry Pi OS install it with 'sudo apt install python3-picamera2', "
    "then create the venv using '/usr/bin/python3 -m venv --system-site-packages .venv'. "
    "For an existing venv, run '/usr/bin/python3 scripts/setup_pi_gateway.py --check' "
    "and follow its safe migration instructions. Do not pip-install a replacement "
    "libcamera stack or fall back to an OpenCV /dev/video2 camera."
)


def preflight_picamera2(shelf_id: str, camera_id: int) -> tuple[Any, dict]:
    """Check the gateway interpreter and Picamera2's public camera index order."""
    try:
        from picamera2 import Picamera2
    except (ImportError, OSError, ValueError) as exc:
        raise RuntimeError(
            f"{PICAMERA2_SETUP_MESSAGE} shelf={shelf_id} python={sys.executable} "
            f"import_error={exc}"
        ) from exc
    try:
        cameras = Picamera2.global_camera_info()
    except Exception as exc:
        raise RuntimeError(
            f"Cannot enumerate Picamera2 cameras for {shelf_id}: {exc}. "
            "Check 'rpicam-hello --list-cameras' and the OS libcamera installation."
        ) from exc
    if type(camera_id) is not int or not 0 <= camera_id < len(cameras):
        raise RuntimeError(
            f"Picamera2 camera_id={camera_id} is unavailable for shelf={shelf_id}; "
            f"available cameras={cameras}. Check 'rpicam-hello --list-cameras' "
            f"and {shelf_id.upper()}_CAMERA_ID. No USB fallback will be used."
        )
    info = cameras[camera_id]
    if "/usb" in str(info.get("Id", "")).lower():
        raise RuntimeError(
            f"Picamera2 camera_id={camera_id} for shelf={shelf_id} points to a USB camera, "
            "not the configured CSI camera. Check 'rpicam-hello --list-cameras'; "
            "no USB fallback will be used."
        )
    logger.info(
        "PICAMERA2_AVAILABLE shelf=%s camera_id=%s model=%s",
        shelf_id, camera_id, info.get("Model", "unknown"),
    )
    return Picamera2, info
