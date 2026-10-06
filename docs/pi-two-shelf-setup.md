# Raspberry Pi 4: C270 + Camera v3 Wide deployment

For the native Picamera2 RGB888/BGR memory convention and a production-path RGB
photo diagnostic without EIM startup, see [camera color contract](camera-color-contract.md).

## Hardware and stock

| Shelf | Camera | Selection | Refill/reference quantities |
| --- | --- | --- | --- |
| shelf_1 | Logitech C270, OpenCV/V4L2 | `/dev/video0`, 320x240, 30 FPS, buffer 1 | Milo 2, Pepsi 2 |
| shelf_2 | Raspberry Pi Camera v3 Wide, IMX708 Wide | Picamera2 public `camera_id=0` | Pocky 1, Nabati 1 (no TH milk) |

`/dev/video1` is not the configured C270 image source. The CSI camera's
`/dev/video2` and `/dev/video3` nodes must not be treated as USB cameras.
Both capture threads run concurrently, each retaining only its latest frame.
One unchanged persistent EIM worker processes all shelf jobs through one FIFO.

## Why rpicam works but the Python import fails

`rpicam-hello` detecting the sensor proves the native camera stack can enumerate
it, not that the gateway interpreter can import its Python bindings. Either the
OS `python3-picamera2` package is missing, or an isolated/custom Python venv cannot
see/use that package. Use the OS interpreter and expose its system packages.
See the official [Picamera2 manual](https://datasheets.raspberrypi.com/camera/picamera2-manual.pdf)
and [Raspberry Pi OS venv documentation](https://www.raspberrypi.com/documentation/computers/os.html#use-python-on-a-raspberry-pi).

There is no runtime sudo/apt installation, pip-only libcamera replacement,
sys.path workaround or silent USB fallback. Picamera2 startup checks import and
enumeration, validates the public camera index, rejects a USB-only substitute,
and logs the detected model before opening capture.

## Setup after pulling, on the Pi only

Stop the gateway before changing its environment or active shelf set. If using
the repository systemd unit:

```bash
sudo systemctl stop smart-vending-pi-gateway.service
cd ~/smart-vending-v2
sudo apt update
sudo apt install python3-picamera2 python3-venv v4l-utils
```

The bootstrap script is explicitly run with OS Python, even if a venv is already
activated. It probes the OS package first and never installs/upgrades dependencies:

```bash
/usr/bin/python3 scripts/setup_pi_gateway.py --check
```

If `.venv` is missing, create it:

```bash
/usr/bin/python3 scripts/setup_pi_gateway.py
```

If `.venv` uses the same OS interpreter but has
`include-system-site-packages = false`, explicitly enable inheritance:

```bash
/usr/bin/python3 scripts/setup_pi_gateway.py --enable-system-site-packages
```

This backs up `pyvenv.cfg` with a unique suffix, then uses the standard venv
builder with system packages, without clearing the venv or replacing pip or
installed gateway/EIM packages. It restores the config if the builder fails.
No ledger, queue, session or configuration data is moved/deleted. If the subsequent
venv import fails, the enabled setting and backup remain available for diagnosis.
Stop the gateway and restore the reported backup to `pyvenv.cfg` to undo that setting.

A different/custom Python ABI is refused, not migrated in place. For that case,
keep a dependency freeze and rename the old environment to a **new, unused**
backup path before creating a fresh OS-Python venv. Do not move the repository or
its durable data. Preserve the old environment until the new one has passed checks.

Activate and verify:

```bash
source ~/smart-vending-v2/.venv/bin/activate
python -c "from picamera2 import Picamera2; print(Picamera2.global_camera_info())"
python -m pip check
```

Only for a fresh venv with gateway dependencies not yet installed:

```bash
sudo apt install portaudio19-dev
python -m pip install -r edge/pi_gateway/requirements.txt -r edge/pi_gateway/requirements-ai.txt
python -m pip check
python -c "from picamera2 import Picamera2; print(Picamera2.global_camera_info())"
```

Do not blindly upgrade working EIM packages during migration. System package
inheritance cannot fix a venv-installed package shadowing the OS stack or a
NumPy/simplejpeg binary incompatibility; inspect the reported import error and
package paths instead of pip-installing replacement libcamera bindings.

## Configuration: merge, do not overwrite deployed secrets or ROIs

If absent, copy `edge/pi_gateway/.env.example` to `edge/pi_gateway/.env` and
`edge/pi_gateway/shelf_config.example.json` to `edge/pi_gateway/shelf_config.json`.
For existing files, preserve a backup and merge these settings/quantities. Keep
backend credentials, serial port, model path, queue/ledger paths and valid ROI/
product-zone polygons. Do not switch `ACTIVE_SHELVES` during an active session;
recovery deliberately rejects a changed shelf set for a persisted baseline.

For the quantity-only Pocky x2 -> x1 deployment, follow
[shelf_2 inventory update](shelf-2-inventory-update.md). Merge only quantities
into the existing runtime JSON; do not copy the example over custom geometry.

```ini
ACTIVE_SHELVES=shelf_1,shelf_2
SHELF_1_CAMERA_TYPE=usb
SHELF_1_CAMERA_SOURCE=/dev/video0
SHELF_1_CAMERA_WIDTH=320
SHELF_1_CAMERA_HEIGHT=240
SHELF_1_CAMERA_FPS=30
SHELF_2_CAMERA_TYPE=picamera2
SHELF_2_CAMERA_ID=0
AI_FUSION_ENABLED=true
SENSOR_FUSION_ENABLED=true
SHELF_CONFIG_PATH=shelf_config.json
VISION_BURST_FRAMES=1
VISION_BASELINE_FRAMES=3
VISION_FINAL_FRAMES=3
BACKGROUND_SYNC_ENABLED=true
```

Set `EIM_MODEL_PATH` to the existing `.eim`. `run_pi_gateway.sh` changes directory
to `edge/pi_gateway`, so the relative JSON path above is valid. Picamera2 retains
its existing video configuration; USB WIDTH/HEIGHT/FPS settings do not apply to it.
Either shelf can still be configured with either camera type. Explicit
`ACTIVE_SHELVES=shelf_1` remains available for single-shelf testing.

## Backend refill: backend host, between sessions only

The seed script stocks four installed products with the quantities in the table and
correct shelf/slot/sensor-channel mappings. It already refuses nonterminal
sessions before changing inventory. The repository update does **not** run it:

```bash
cd ~/smart-vending-v2/backend
../.venv/bin/python ../scripts/seed_demo.py --inventory-only CAB-DEMO-001
```

Use the backend's `.venv313/bin/python` instead if that is its configured runtime.
Run only after the active session has ended and the physical refill matches the
requested stock. Do not automatically refill between customers. Inventory at the
next baseline is fetched from the backend; seed quantities are reference data,
not a static unlock requirement.

## Final hardware verification and startup

Close camera previews/other camera owners before starting capture:

```bash
cd ~/smart-vending-v2
source .venv/bin/activate
v4l2-ctl --list-devices
v4l2-ctl -d /dev/video0 --list-formats-ext
rpicam-hello --list-cameras
python -c "from picamera2 import Picamera2; print(Picamera2.global_camera_info())"
bash scripts/run_pi_gateway.sh
```

Expected key startup logs (USB driver actual mode may differ, with a warning):

```text
Active shelves: shelf_1,shelf_2
CAMERA_CONFIG shelf=shelf_1 type=usb source=/dev/video0 backend=V4L2
CAMERA_CONFIG shelf=shelf_1 requested=320x240@30 actual=320x240@30
PICAMERA2_AVAILABLE shelf=shelf_2 camera_id=0 model=imx708_wide
CAMERA_CONFIG shelf=shelf_2 type=picamera2 camera_id=0 model=imx708_wide
Persistent Edge Impulse worker ready | model=...
```

At QR authorization both load cells must provide real readings and become
stable. A legacy `STATUS weight=...` seeds only the primary shelf; it does not
invent shelf_2 data. Verify independent shelf_2 UART weight lines are present.
Missing shelf_2 weight or an invalid baseline must leave unlock blocked.

After a matched physical/backend refill, expect a baseline match for each shelf:

```text
BASELINE_AUTO_TRIGGERED session=... shelf=shelf_1
BASELINE_AUTO_TRIGGERED session=... shelf=shelf_2
BASELINE_INVENTORY_MATCH session=... shelf=shelf_1 detected={'milo_180ml': 2, 'pepsi_can_330ml': 2} ...
BASELINE_INVENTORY_MATCH session=... shelf=shelf_2 detected={'nabati_cheese_50g': 1, 'pocky_strawberry_38g': 1} ...
UART -> ESP32 | UNLOCK
```

Each later customer uses current backend inventory, which can be lower after
successful purchases. Verify both cameras' orientation, color, field of view,
focus/exposure, five-label counts, actual USB mode and shutdown/restart on the Pi.
CI uses mocked Picamera2; it cannot validate the camera/cable/OS stack or HX711s.
No detector tuning, rapid-interaction reconciliation, labels, inference policy,
TempCart, WebSocket or payment changes are part of this setup task.

## Changed files and validation

Gateway/environment:

- `edge/pi_gateway/camera_pipeline.py`
- `edge/pi_gateway/picamera2_support.py` (new)
- `edge/pi_gateway/config.py`
- `edge/pi_gateway/.env.example`
- `edge/pi_gateway/shelf_config.py`
- `edge/pi_gateway/shelf_config.example.json`
- `scripts/setup_pi_gateway.py` (new)
- `scripts/run_pi_gateway.sh`

Backend demo/refill and tests:

- `backend/app/core/demo_product_catalog.py`
- `scripts/seed_demo.py` (refill docstring; active-session guard unchanged)
- `backend/tests/test_single_shelf_demo.py` (updated for the new installed layout)
- `edge/pi_gateway/tests/test_demo_baseline_startup.py` (explicit single-shelf mode)
- `edge/pi_gateway/tests/test_two_shelf_vision.py` (new defaults, generic mapping retained)
- `edge/pi_gateway/tests/test_pi_camera_setup.py` (new)
- `edge/pi_gateway/tests/test_pi_gateway_bootstrap.py` (new)

Documentation:

- `README.md`
- `docs/pi-two-shelf-setup.md` (new)
- `docs/distributed-run.md`
- `docs/two-shelf-vision-architecture.md`
- `docs/sensor_fusion_architecture.md`
- `docs/single-shelf-demo.md`
- `docs/PROJECT_CONTEXT.md`

Validation on the development host:

- `.venv313/bin/python -m pytest -q`: **507 passed**, including 23 new camera,
  bootstrap and two-shelf baseline cases. Backend stock/slot/idempotent-refill and
  active-session refusal tests cover the installed four-SKU layout and retained five-label catalog.
- `git diff --check`: clean.
- `bash -n scripts/run_pi_gateway.sh`: passed.
- Real Pi apt/venv migration, IMX708 capture, C270 driver mode and physical baseline
  checks remain operator/hardware validation; no apt command or real stock refill
  was executed on the development host.

Pre-existing changes to the demo database, firmware, mobile and realtime backend
were preserved and are not changes made by this setup task.
