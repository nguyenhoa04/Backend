# Physical door / lock lifecycle fix — 2026-10-08

This follow-up preserves the checkout architecture in [door-close-checkout.md](door-close-checkout.md).
No hardware was flashed or Pi deployment performed during development.

Firmware commit: `03450219a433771e9b96d2fe265592d272ed4eeb`, pushed to
`feat/calibration-store` before the Backend submodule pointer update.

The firmware had two independent bugs in `door_session_service.c`: WAITING_FOR_OPEN
accepted an existing OPEN level, and ACTIVE still closed the relay after 5000 ms
from UNLOCK. An old physical boundary also remained stored across a subsequent
unlock and could become eligible again after a no-open timeout.

Now CLOSED/IDLE + UNLOCK enters WAITING_FOR_OPEN, unlocks the relay, and waits for
a new three-sample debounced CLOSED -> OPEN before emitting DOOR: opened and
SESSION: started. The timer remains exactly 5000 ms and applies only to
WAITING_FOR_OPEN. Once ACTIVE, the relay stays on until a real debounced OPEN ->
CLOSED records the boundary, sends DOOR: closed, locks the relay and ends the MCU
session. The Pi continues to own checkout, SESSION_FINAL and Backend ACK admission.

Already-open UNLOCK emits `ERROR: DOOR_OPEN_BEFORE_UNLOCK` and no synthetic door or
session event. Duplicate non-IDLE unlocks cannot reset the timeout. Pi preserves
the rejection's abnormal reason, without starting checkout from that error.

`door_session_service_get_close_boundary()` remains read-only. Only a real ACTIVE
close records its immutable tick. Reopen invalidates final-snapshot eligibility;
idle re-close cannot create a replacement boundary. New unlock invalidates an old
boundary. STATUS, relay OFF, LOCK: locked and SESSION: ended do not create checkout.

Pi logs parsed physical events at INFO with session ID, state, previous state,
lock/relay state and open/close timestamps. DOOR_CLOSE_IGNORED_BEFORE_OPEN includes
that metadata and session status. `uart_parser.py` already correctly normalizes
physical DOOR messages and parses ERROR; its behavior needed no change.

Files in the firmware commit:

- `esp32_node_1/components/door_session_service/door_session_service.c`
- `esp32_node_1/tests/door_close_test.c`
- `esp32_node_1/tests/host_stubs/freertos/FreeRTOS.h`
- `esp32_node_1/docs/physical-door-lock-lifecycle.md`

Files in the Backend commit:

- `edge/pi_gateway/session_controller.py`
- `edge/pi_gateway/tests/test_checkout.py`
- `edge/pi_gateway/tests/test_uart_parser.py`
- `docs/physical-door-lock-lifecycle.md`, documentation link in `docs/door-close-checkout.md`
- `firmware` submodule pointer

WeightOnset, parallel AI/settling, Sensor Fusion, CONFIRMED-only TempCart projection,
Ledger/atomic Outbox, interaction_sequence/cart_version, parallel lock/drain/final
weight, FINAL_WEIGHT_SNAPSHOT, FAST_FINAL/targeted recovery/REVIEW_REQUIRED,
idempotent SESSION_FINAL, AWAITING_EVENTS, atomic payment, Flutter versions and
SESSION_READY after Backend ACK remain unchanged. LOCK_CLOSE_IS_DOOR_CLOSE is
still disabled as physical evidence, even if a legacy configuration sets it true.

Persisted offset/scale and calibration_store are unchanged. No startup tare,
NVS erase, erase-flash, hardcoded calibration values, runtime calibration data,
database or build artifact is included. Occasional HX711 timeout warnings remain
a separate ADC investigation.

Validation from the Backend root:

```bash
python3 firmware/esp32_node_1/tests/run_door_close_tests.py
python3 firmware/esp32_node_1/tests/run_weight_snapshot_tests.py
python3 firmware/esp32_node_1/tests/run_calibration_runtime_tests.py
.venv313/bin/python -m pytest -q edge/pi_gateway/tests/test_checkout.py \
  edge/pi_gateway/tests/test_uart_parser.py edge/pi_gateway/tests/test_esp32_node_1_contract.py
DATABASE_URL=sqlite:////private/tmp/door-lifecycle-regression.db \
  .venv313/bin/python -m pytest -q backend/tests edge/pi_gateway/tests
```

Results: 16 door cases, 8 snapshot groups and 14 calibration/runtime groups passed.
Affected Pi suite: 73 passed. Combined suite: 777 passed, 1 skipped (opt-in benchmark),
including all 508 Pi tests and 269 Backend tests. Full ESP-IDF 6.2 build passed in
`/private/tmp/checkout-final-esp32-build` using `/private/tmp/checkout-final-sdkconfig`.
The sandbox initially blocked the component manager's macOS process inspection;
the approved rerun completed. ESP-IDF emitted SDK Kconfig/private-include warnings;
no project compile failure remained. Whitespace checks passed in both repositories.

On the Pi, finish any active session first. Using the documented repository path
(`/home/pi/Backend`; substitute the actual clone path if different):

```bash
sudo systemctl stop smart-vending-pi-gateway.service
cd /home/pi/Backend
git switch refactor/restructure-monorepo-v2
git pull --ff-only origin refactor/restructure-monorepo-v2
git submodule update --init --recursive
```

Build/flash the updated ESP32 using its existing ESP-IDF installation and the
actual serial port (Linux example below). The temporary sdkconfig copy keeps
build output/config rewrites out of the checkout; this does not touch device NVS.

```bash
source /path/to/esp-idf/export.sh
cd /home/pi/Backend/firmware/esp32_node_1
cp sdkconfig /tmp/door-lifecycle-sdkconfig
idf.py -B /tmp/door-lifecycle-build -D SDKCONFIG=/tmp/door-lifecycle-sdkconfig build
idf.py -B /tmp/door-lifecycle-build -D SDKCONFIG=/tmp/door-lifecycle-sdkconfig \
  -p /dev/ttyUSB0 flash monitor
```

Do not run erase-flash, erase NVS, TARE or CALIBRATE. Exit the USB monitor with
Ctrl+] when finished; the gateway owns its Pi UART. Start the existing service:

```bash
sudo systemctl start smart-vending-pi-gateway.service
sudo journalctl -u smart-vending-pi-gateway.service -f -o cat
```

On this developer Mac, the validated build can be regenerated/flashed using:

```bash
source /Users/thanhhoa/.espressif/python_env/idf6.2_py3.13_env/bin/activate
source /Users/thanhhoa/esp/esp-idf/export.sh
cd /Users/thanhhoa/Documents/Backend/firmware/esp32_node_1
idf.py -B /private/tmp/checkout-final-esp32-build \
  -D SDKCONFIG=/private/tmp/checkout-final-sdkconfig build
idf.py -B /private/tmp/checkout-final-esp32-build \
  -D SDKCONFIG=/private/tmp/checkout-final-sdkconfig \
  -p /dev/cu.usbserial-REPLACE_ME flash monitor
```

Expected ESP32 logs, with cabinet initially CLOSED (SDK prefixes omitted):

```text
MC-38 ready | GPIO=5 | raw=0 | door=closed | lock=locked | session=idle
UNLOCK command received
UNLOCK_REQUEST door=closed session=idle lock=locked relay=off
RELAY ON (UNLOCK)
SESSION_TRANSITION old=idle new=waiting_for_open reason=unlock_accepted
DOOR_TRANSITION GPIO=5 raw=1 previous_state=closed debounced_state=open session=waiting_for_open
MC-38 changed | GPIO=5 | raw=1 | door=open
SESSION_TRANSITION old=waiting_for_open new=active reason=physical_open
Purchase session started
... hold door open beyond five seconds: remain ACTIVE, relay ON ...
DOOR_TRANSITION GPIO=5 raw=0 previous_state=open debounced_state=closed session=active
MC-38 changed | GPIO=5 | raw=0 | door=closed
PHYSICAL_CLOSE_BOUNDARY tick=... time_ms=... door=closed session=active
RELAY OFF (LOCK)
SESSION_TRANSITION old=active new=idle reason=physical_close
Purchase session ended
```

Expected normal UART order:

```text
LOCK: unlocked
DOOR: opened
SESSION: started
DOOR: closed
LOCK: locked
SESSION: ended
```

Expected Pi logs (previous state may be unknown until the first STATUS):

```text
DOOR_EVENT_RECEIVED session=<id> state=open previous_state=closed lock_state=unlocked relay_state=... door_opened_at=None door_closed_at=None
DOOR_EVENT_RECEIVED session=<id> state=closed previous_state=open lock_state=unlocked relay_state=... door_opened_at=... door_closed_at=None
CHECKOUT_STAGE session=<id> stage=door_closed_detected ...
CHECKOUT_STAGE session=<id> stage=lock_started ...
CHECKOUT_STAGE session=<id> stage=drain_started ...
CHECKOUT_STAGE session=<id> stage=final_weight_started ...
CHECKOUT_STAGE session=<id> stage=lock_confirmed ...
CHECKOUT_STAGE session=<id> stage=drain_completed ...
CHECKOUT_STAGE session=<id> stage=final_weight_stable ...
CHECKOUT_STAGE session=<id> stage=fast_final_decided ...
CHECKOUT_STAGE session=<id> stage=session_final_committed ...
... Backend COMPLETED ACK after atomic payment ...
SESSION_READY session=<id> final_event=<id>:final
```

FAST_FINAL depends on the existing weight/fusion/safety checks; abnormal evidence
still takes recovery or REVIEW_REQUIRED. These are expected logs, not measurements
from a real cabinet. Hardware acceptance: open only after UNLOCK, hold open beyond
five seconds, then close; also verify never-opening and already-open rejection.
