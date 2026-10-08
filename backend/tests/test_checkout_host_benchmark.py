"""Opt-in measured host checkout; simulated MCU/cameras, real edge DB/API/WS.

CHECKOUT_BENCH_LOG=/tmp/checkout.log CHECKOUT_BENCH_RUNS=20 python -m pytest \
  backend/tests/test_checkout_host_benchmark.py -q
No Raspberry Pi, actual HTTP network, model, or Flutter rendering is measured.
"""
import json
import logging
import os
from pathlib import Path
import time

import httpx
import pytest

from backend_event_sync import BackendEventSync
from app.core.config import settings
from app.core.security import create_access_token
import sys
sys.path.insert(0, str(Path(__file__).parents[2] / "edge/pi_gateway/tests"))
from test_checkout import pipeline, result
from test_session_finalization import checkout_case


@pytest.mark.skipif(not os.environ.get("CHECKOUT_BENCH_LOG"), reason="Opt-in timed host benchmark")
@pytest.mark.parametrize("run", range(int(os.environ.get("CHECKOUT_BENCH_RUNS", "1"))))
def test_host_close_to_backend_receipt(pipeline, checkout_case, caplog, run):
    p, c = pipeline, checkout_case
    settings.AUTO_PAY_ON_FINALIZE = True; caplog.set_level(logging.INFO)
    session_id = str(c["session"].id)
    p.processor.start_session(session_id); p.checkout.begin(session_id, p.weights)
    p.backend._resolved_cabinet_id = str(c["cabinet"].id)
    from dataclasses import replace
    p.backend._settings = replace(p.settings, device_code=c["cabinet"].device_code, device_key=c["headers"]["X-Device-Key"])
    def forward(request):
        response = c["client"].request(request.method, request.url.path,
            content=request.content, headers={**dict(request.headers), **c["headers"]})
        return httpx.Response(response.status_code, content=response.content)
    p.backend._client.close()
    p.backend._client = httpx.Client(transport=httpx.MockTransport(forward), base_url="http://backend/api/v1")
    p.processor.commit_reconciliation([result()]); p.detector.reset({"shelf_1": 570, "shelf_2": 452})
    p.backend.sync_pending_queue(lane="commerce")
    assert all(item.status == "sent" for item in p.queue.list_all())
    token = create_access_token(str(c["user"].id))
    sync = BackendEventSync(p.backend)
    with c["client"].websocket_connect(f"/api/v1/ws/sessions/{session_id}/temp-cart") as ws:
        ws.send_json({"type": "authenticate", "access_token": token, "include_lifecycle": True})
        ws.receive_json(); ws.receive_json(); ws.receive_json()  # Auth + authoritative cart/lifecycle.
        sync.start()
        try:
            closed = time.monotonic()
            p.checkout.close(session_id, now=closed); p.checkout.confirm_lock(door_closed=True)
            for i in range(5):
                time.sleep(.11)  # Simulated distinct ADC frames, measured elapsed time.
                for shelf, weight in {"shelf_1": 570, "shelf_2": 452}.items():
                    p.checkout.observe_final_weight(shelf, time.monotonic(), weight, sample_sequence=i)
                final = p.checkout.advance(time.monotonic())
            assert final["final_status"] == "FAST_FINAL" and not p.worker.calls
            deadline = time.monotonic() + 5
            while not p.backend.session_final_ack(session_id) and time.monotonic() < deadline: time.sleep(.005)
            assert p.backend.session_final_ack(session_id)["ack_state"] == "COMPLETED"
            receipt = ws.receive_json()
            if receipt["data"]["status"] != "completed": receipt = ws.receive_json()
            assert receipt["data"]["status"] == "completed"
            assert receipt["data"]["wallet_balance"] == "88000.00"
        finally:
            sync.stop(); p.backend._client.close()
    with Path(os.environ["CHECKOUT_BENCH_LOG"]).open("a") as output:
        for record in caplog.records:
            message = record.getMessage()
            if message.startswith(("CHECKOUT_RECORD ", "CHECKOUT_STAGE ")): output.write(message + "\n")
