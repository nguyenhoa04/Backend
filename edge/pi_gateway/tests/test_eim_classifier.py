"""EimClassifier against a stand-in .eim that speaks the Edge Impulse runner protocol.

Needs requirements-vision.txt (numpy, opencv, edge_impulse_linux); skipped otherwise.
"""

import stat
import sys
import textwrap

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")
try:
    pytest.importorskip("edge_impulse_linux.image")
except ImportError:  # pragma: no cover - raised when pyaudio (imported by the SDK) is missing
    pytest.skip("edge_impulse_linux needs pyaudio", allow_module_level=True)

from gateway.vision import EimClassifier  # noqa: E402


FAKE_EIM = textwrap.dedent(
    """\
    import json, os, socket, sys
    from multiprocessing import shared_memory
    import numpy as np
    W = H = 320
    use_shm = os.environ.get("FAKE_EIM_SHM") == "1"
    shm = shared_memory.SharedMemory(create=True, size=W * H * 4) if use_shm else None
    params = {"labels": ["milo", "nabati", "pepsi", "pocky", "th_milk"], "model_type": "object_detection",
              "image_input_width": W, "image_input_height": H, "image_channel_count": 3,
              "image_resize_mode": "fit-shortest"}
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); srv.bind(sys.argv[1]); srv.listen(1)
    conn, _ = srv.accept(); buf = b""
    def reply(obj): conn.sendall(json.dumps(obj).encode() + b"\\x00")
    def result(features, via):
        red = np.asarray(features, dtype=np.float32) // 65536
        n = 2 if float(red.mean()) > 127 else 1
        boxes = [{"label": "pepsi", "value": 0.9, "x": 5, "y": 5, "width": 20, "height": 40} for _ in range(n)]
        boxes.append({"label": "milo", "value": 0.2, "x": 0, "y": 0, "width": 5, "height": 5})
        return {"bounding_boxes": boxes, "via": via}
    try:
        while True:
            chunk = conn.recv(1 << 20)
            if not chunk: break
            buf += chunk
            try: msg = json.loads(buf); buf = b""
            except json.JSONDecodeError: continue
            if "hello" in msg:
                resp = {"id": msg["id"], "success": True, "model_parameters": params}
                if shm: resp["features_shm"] = {"name": shm.name, "type": "float32", "elements": W * H}
                reply(resp)
            elif "classify_shm" in msg:
                arr = np.ndarray((W * H,), dtype=np.float32, buffer=shm.buf)
                reply({"id": msg["id"], "success": True, "result": result(arr, "shm"), "timing": {"classification": 7}})
            elif "classify" in msg:
                reply({"id": msg["id"], "success": True, "result": result(msg["classify"], "json"), "timing": {"classification": 7}})
    finally:
        if shm: shm.close(); shm.unlink()
    """
)


@pytest.fixture
def fake_eim(tmp_path):
    path = tmp_path / "fake.eim"
    path.write_text(f"#!{sys.executable}\n{FAKE_EIM}")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


@pytest.mark.parametrize("shm", [True, False], ids=["shared-memory", "json"])
def test_classify_through_sdk(fake_eim, monkeypatch, shm):
    monkeypatch.setenv("FAKE_EIM_SHM", "1" if shm else "0")
    classifier = EimClassifier(fake_eim)
    classifier.start()
    try:
        assert classifier.labels == ["milo", "nabati", "pepsi", "pocky", "th_milk"]
        assert classifier.uses_fast_path is shm

        bright = np.full((480, 640, 3), 200, dtype=np.uint8)
        detections, timing = classifier.classify(bright)
        assert [d.label for d in detections] == ["pepsi", "pepsi", "milo"]
        assert timing["inference"] == 7.0
        assert timing["preprocess"] > 0

        dark = np.full((480, 640, 3), 10, dtype=np.uint8)
        detections, _ = classifier.classify(dark)
        assert sum(d.label == "pepsi" for d in detections) == 1
    finally:
        classifier.stop()


def test_numpy_features_match_sdk_features():
    from edge_impulse_linux.image import get_features_from_image_with_studio_mode

    from gateway.vision import pack_rgb_features, resize_for_model

    rng = np.random.default_rng(0)
    for shape in [(480, 640, 3), (640, 480, 3), (720, 1280, 3)]:
        frame = rng.integers(0, 256, shape, dtype=np.uint8)
        for mode in ("fit-shortest", "fit-longest", "squash"):
            expected, _ = get_features_from_image_with_studio_mode(frame, mode, 320, 320, False)
            assert np.array_equal(np.asarray(expected, dtype=np.float32), pack_rgb_features(resize_for_model(frame, 320, 320, mode)))
