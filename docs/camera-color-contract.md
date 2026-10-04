# Production shelf camera color contract

Both production shelf sources publish **uint8, nonempty H x W x 3 RGB** arrays
to `LatestFrameBuffer`. Published images are read-only. The inference engine
keeps the channels unchanged and ensures C-contiguity before SDK feature packing.
The legacy `FrameGrabber` BGR adapter is not the two-shelf inference path.

## Root cause and normalization boundary

The [official Picamera2 manual](https://datasheets.raspberrypi.com/camera/picamera2-manual.pdf)
(Image Formats, Appendix A) documents that libcamera format names are not NumPy
channel order. `RGB888` capture arrays contain B, G, R bytes; `BGR888` arrays
contain R, G, B bytes. This is a pixel-format/memory convention, not a sensor defect.

| Path | Native array order | Interpretation / conversion |
| --- | --- | --- |
| C270 OpenCV/V4L2 capture | BGR | Existing channel-reversed RGB view at capture; unchanged |
| IMX708 Picamera2 `main={"format": "RGB888"}` | BGR | `_normalize_picamera2_rgb()` reverses channels once, producing contiguous RGB |
| `LatestFrameBuffer` / `ShelfCameraManager` | RGB | Share immutable latest frame; no conversion |
| `EdgeImpulseInferenceEngine` | RGB | Model-metadata resize/letterbox only; no channel conversion |
| `PIL.Image.fromarray()` diagnostic saver | Expects RGB | Saves the published RGB directly; no extra swap |
| OpenCV `imwrite()` | Expects BGR | Not used for the diagnostic's RGB image |
| `rpicam-still` encoded file | JPEG, not a native ndarray | Its format-aware encoding is not evidence that a native capture array is RGB |

Before the fix, Picamera2's native BGR array was published unchanged and treated
as RGB by the SDK (and by plain PIL array saving). That publication boundary was
the first incorrect interpretation. Picamera2's own
[array/PIL/JPEG helpers](https://github.com/raspberrypi/picamera2/blob/main/picamera2/request.py)
retain native order for arrays but select the proper raw decoder/encoder for
image files. Bypassing those helpers requires explicit capture normalization.
The [Edge Impulse SDK](https://github.com/edgeimpulse/linux-sdk-python/blob/master/edge_impulse_linux/image.py)
expects RGB and does not fix incoming BGR. The existing fit-longest preprocessing,
model, labels, confidence, camera mapping and all commerce/fusion logic are unchanged.

## Exposure, white balance and startup

The gateway does not disable AE/AWB or set manual `ExposureTime`, `AnalogueGain`
or `ColourGains`. Picamera2's video configuration leaves these controls to the
OS camera stack. Raspberry Pi's default
[AGC/AEC implementation](https://github.com/raspberrypi/libcamera/blob/main/src/ipa/rpi/controller/rpi/agc_channel.cpp)
starts without fixed exposure/gain, and its
[AWB implementation](https://github.com/raspberrypi/libcamera/blob/main/src/ipa/rpi/controller/rpi/awb.cpp)
starts in automatic mode. Leave these defaults alone; no software saturation,
contrast or color correction was added.

Startup frames can precede AE/AWB convergence. Production capture workers run
from gateway startup, including while idle: start the gateway and allow about
two seconds under the intended cabinet lighting before scanning the first QR.
This is a startup procedure, not a per-interaction wait or a guaranteed
convergence detector. A sudden lighting change may need longer convergence.
Baseline count validation still blocks unlock if counts do not match.

The diagnostic defaults to a two-second warm-up, then requests a newer frame.
Use `--warmup-seconds 5` to compare exposure/white balance after more settling.
If the normalized image still has a cast, check a neutral white/grey target,
cabinet lighting, OS tuning and camera metadata on the actual Pi before changing
any gains. Channel order is verified in code; actual hardware color/convergence
has not been measured by the repository tests.

## Pi diagnostic (no EIM, UART, HTTP, session or cart startup)

Run only when no shopping session is active. Stop the gateway and close all
camera previews first: two processes cannot own the same CSI camera. From the
repository root, using the same OS-compatible venv as production:

```bash
sudo systemctl stop smart-vending-pi-gateway.service
cd ~/smart-vending-v2
source .venv/bin/activate
python scripts/test_shelf_camera.py --shelf shelf_2 --output ~/pi3_shelf2_fixed.jpg
python scripts/test_shelf_camera.py --shelf shelf_1 --output ~/c270_shelf1_rgb.jpg
```

For a foreground gateway, stop it instead of the systemd service. If your clone
has a different name, substitute that repository directory. The script uses the
production `build_camera_manager()` factory and `.env` camera type/ID/source/mode,
but initializes only the requested shelf. It rejects shelves absent from
`ACTIVE_SHELVES`; it never activates another shelf or fabricates a camera frame.
An alternate environment file can be passed with `--env /path/to/gateway.env`.

Expected shelf_2 log (model name/actual shape can vary):

```text
PICAMERA2_AVAILABLE shelf=shelf_2 camera_id=0 model=imx708_wide
CAMERA_CONFIG shelf=shelf_2 type=picamera2 camera_id=0 model=imx708_wide format=RGB888 native_order=BGR published_order=RGB
CAMERA_TEST_WARMUP shelf=shelf_2 seconds=2
CAMERA_TEST shelf=shelf_2 shape=(720, 1280, 3) dtype=uint8 color_space=RGB output=/home/<user>/pi3_shelf2_fixed.jpg
```

The saved image is the full-resolution RGB frame delivered **to the inference
engine**, before model-sized fit-longest letterboxing. There is no diagnostic-only
resize, crop, channel swap or enhancement. JPEG quality 95 with no chroma
subsampling keeps it suitable for visual checks, but JPEG remains lossy. Use
`--output ~/pi3_shelf2_fixed.png` for exact lossless pixel comparison.

Copy the image to your Mac for visual inspection, for example from the Mac:

```bash
scp <pi-user>@<pi-host>:~/pi3_shelf2_fixed.jpg ~/Downloads/pi3_shelf2_fixed.jpg
```

After the diagnostic exits (including failure), its camera is stopped/closed.
Restart whichever gateway runner you normally use. For systemd:

```bash
sudo systemctl start smart-vending-pi-gateway.service
```

Verify natural red/blue/green colors, white balance after warm-up, actual IMX708
frame dimensions, both-camera startup/cleanup, and baseline/interaction detections
on the Pi. CI verifies synthetic channel order and lifecycle, not physical optics
or the deployed libcamera tuning.
