# Edge product-event tracking for the smart cabinet

This document records the repository state inspected on 2026-09-26 and proposes
the smallest safe path from object detections to billable product events. The
reference video demonstrates a user-facing flow only. It is not evidence of the
vendor's internal algorithm.

## 1. Current repository truth

### Current end-to-end flow

```mermaid
flowchart TD
    A[Flutter scans static cabinet QR] --> B[Backend authorizes session]
    B --> C[Pi polls pending-unlock]
    C --> D[Pi sends UART UNLOCK]
    D --> E[ESP32 unlocks relay]
    D --> G[Backend currently moves session to shopping on unlock_sent]
    E --> F[MC-38 emits DOOR opened and backend records it]
    G --> H[ESP32 publishes SHELF_n total weight]
    G --> I[Edge Impulse emits best label and box]
    H --> J[StableWeightEngine creates signed delta]
    I --> K[AiWeightFusion uses recent stable labels]
    J --> K
    K -->|accepted| L[Pi mutates in-memory TempCart]
    K -->|uncertain| M[Increment uncertain_events]
    L --> N[POST full temp-cart snapshot]
    N --> O[Backend normalizes SKU, price and inventory]
    O --> P[Backend broadcasts snapshot over WebSocket]
    P --> Q[Flutter updates cart]
    F --> R[MC-38 emits DOOR closed]
    R --> Z{Trusted empty cart?}
    Z -->|yes| ZA[Backend completes empty session]
    Z -->|no| S[Backend moves session to pending_checkout]
    S --> T{Any unresolved event?}
    T -->|yes| U[Block automatic checkout; review required]
    T -->|no| V[Pi sends cart_ready]
    V --> W[Pi calls finalize-cart with idempotency key]
    W --> X[Backend creates one order and decrements inventory]
    X --> Y[Wallet auto-payment completes session]
```

### What already works

| Area | Repository implementation | Status |
|---|---|---|
| QR/session/unlock | `SessionController` polls pending unlock and sends `UNLOCK`; backend state machine handles authorization and shopping | Implemented |
| Physical door | ESP32 `door_session_service` debounces MC-38 and emits `DOOR: opened/closed` | Implemented; door event is authoritative |
| Loadcell | ESP32 emits `SHELF_1/2: TOTAL=...`; Pi parses and stabilizes the primary shelf | Implemented for one selected shelf only |
| Edge inference | `VisionRunner` runs the `.eim` model locally and records stable label, confidence and bounding box | Implemented |
| AI + weight fusion | `AiWeightFusion` checks recent labels against a stable signed weight delta and catalog tolerance | Implemented, but it is observation matching rather than action tracking |
| Temporary cart | Accepted fusion mutates `TempCart` and immediately posts a full snapshot | Implemented |
| App update | Backend broadcasts temp-cart snapshots by authenticated WebSocket; Flutter reconnects and has REST fallback | Implemented |
| Finalization/payment | `cart_ready` then idempotent `finalize-cart`; backend normalizes inventory and can auto-pay by wallet | Implemented |
| Retry/deduplication | Pi durable request queue and backend idempotency protect device events/finalization | Implemented for those writes |
| Live AI visibility | Optional Pi MJPEG preview shows the camera image, label, confidence and box | Implemented for diagnostics |

### What is missing or inconsistent

1. `VisionRunner` keeps only the best detection per frame and uses consecutive
   label stability. It has no object identity, trajectory, entry/exit zones or
   crossing direction. A visible box therefore cannot prove pickup or return.
2. Fusion means “a compatible label was recently visible while weight changed”.
   It does not prove that the same physical item crossed the cabinet boundary.
3. Mixed simultaneous pickup is not safely resolvable. Weight combination logic
   can estimate quantity, but the observation buffer cannot associate multiple
   distinct tracks with one loadcell transition.
4. ESP32 publishes two shelves, while Pi ignores every shelf other than
   `PRIMARY_SHELF_ID`. There is no configured shelf/slot/ROI mapping in the
   backend database.
5. The runtime source catalogs contain five cartons: Milo 110 g, TH Milk 113 g,
   Ovaltine 183 g, Vinamilk Chocolate 188 g and Vinamilk Less Sugar 187 g.
6. The previous six-product catalog and its AI labels are retired. The deployed
   model must be retrained or replaced with the five current labels before
   event validation.
7. A gateway restart can recover the active session identifier but clears the
   in-memory cart and weight baseline. It cannot safely reconstruct pending
   physical actions from the backend snapshot.
8. Temp-cart is a replaceable full snapshot, which is suitable for UI state,
   but there is no persistent edge event ledger containing evidence and a
   deterministic event ID.
9. The repository contains no YOLO/NCNN inference adapter or output parser.
   Only the Edge Impulse runner is integrated, so YOLO/NCNN output cannot yet be
   audited or substituted safely.
10. The requested state order says `DOOR: opened` starts shopping, but the current
    backend transitions `authorized -> shopping` on `unlock_sent`; `door_opened`
    is then recorded as the physical confirmation. Changing that state boundary
    is possible, but it is separate from product-event tracking and must be
    coordinated with unlock timeout/recovery behavior.

The project context document contains older statements about app polling and
firmware shelf count. Runtime code is authoritative: WebSocket is present and
the current ESP32 firmware declares two shelves.

## 2. Proposed event pipeline

Keep the current backend temp-cart/finalization API. Replace only the edge-side
decision layer, then add audit fields later if required.

```text
camera capture (latest-frame slot + timestamps)
  -> detector adapter (Edge Impulse or YOLO/NCNN normalized output)
  -> multi-object tracker (track_id and short occlusion recovery)
  -> geometric zones (inside shelf, exit gate, outside/unknown)
  -> action candidates (pickup/return state machines)
  -> loadcell transition correlation per shelf
  -> hypothesis scoring and uniqueness check
  -> confirmed picked/returned event OR unresolved event
  -> local event ledger -> TempCart snapshot -> backend -> WebSocket -> Flutter
```

Normalized detector output should be independent of the model runtime:

```text
Detection {
  frame_id, captured_at_monotonic, inferred_at_monotonic,
  label, confidence, bbox_xyxy, model_id
}
```

Each tracker entry should retain `track_id`, label score history, recent boxes,
zone history, first/last timestamp, velocity, and missed duration. Start with a
small IoU/centroid tracker plus label-cost matching; use ByteTrack only if the
recorded data shows that the simpler tracker fragments objects too often.

### When a prediction becomes a confirmed product event

A prediction is never an event by itself. Confirm `picked(sku, quantity)` only
when all required evidence is true:

1. The door/session permits shopping and every input timestamp belongs to that
   session.
2. One or more temporally stable tracks move from the calibrated inside region
   through the exit gate toward outside/unknown. A track may be briefly hidden
   by a hand, within a configured missed-time limit.
3. The corresponding shelf produces a stable negative weight transition within
   the correlation window.
4. Track labels mapped to SKU and their catalog weights form a unique hypothesis
   compatible with the measured delta. Aggregated class confidence and the
   margin over the second-best hypothesis must meet thresholds.
5. The deterministic event ID has not already been committed.

Confirm `returned(sku, quantity)` with the reverse trajectory and a stable
positive shelf transition. If the camera misses the reverse trajectory, allow a
weight-only return only when the existing cart and measured weight have exactly
one possible SKU/quantity solution. Otherwise create an unresolved event.

A suitable event ID is
`session_id:shelf_id:weight_transition_sequence`. Store it with its evidence and
applied status before mutating the cart. A repeated detector observation cannot
then add the item twice.

Do not send `cart_ready` or call `finalize-cart` while there is a pending or
unresolved physical transition. The safety gate added to `SessionController`
now blocks automatic checkout when `uncertain_events > 0`; the future ledger
should replace that counter with explicit unresolved records.

## 3. Camera FPS versus inference FPS on Raspberry Pi 4

Never enqueue every camera frame for inference. A slow model would process stale
actions seconds after they occurred.

Use three components:

1. A capture thread continuously reads the C270, assigns a monotonic timestamp
   and sequence, and atomically replaces a single latest-frame slot. Request a
   V4L2/OpenCV buffer of one where supported.
2. An inference worker takes the newest frame after completing the previous
   inference. Frames overwritten meanwhile are deliberately dropped. Record
   capture-to-inference age and reject frames older than a maximum age.
3. Maintain only a bounded, low-resolution ring buffer (for example 1–2 seconds)
   for diagnostics or short loadcell-triggered bursts. It is not an inference
   FIFO. When the loadcell starts moving, temporarily increase inference cadence
   or prioritize the newest ring-buffer frame; never replay the entire buffer.

Camera capture can remain 20–30 FPS while inference runs at its sustainable
rate. Fast actions are protected by an exit-gate view, loadcell transition
timestamps and a short pre/post-trigger ring—not by building a long queue.
Measure actual p50/p95 inference time before choosing correlation windows.

On `DOOR: closed`, establish a barrier timestamp. Accept only results whose
`captured_at <= close_time`; allow a short bounded drain for already captured
frames, reconcile all candidates, then finalize only if the ledger is clean.

## 4. Hard cases and safe decisions

| Case | Safe handling |
|---|---|
| Hand occludes product | Keep the track alive briefly using motion/IoU; require loadcell sign and exit-zone evidence. If identity is lost and weight admits multiple SKUs, mark unresolved. |
| Two identical items together | Confirm quantity only if the weight multiple and track evidence agree within calibrated tolerance. |
| Two different products together | Enumerate combinations only from tracks near the gate and require one unique weight-compatible combination. Otherwise unresolved. |
| Wrong class / similar cartons | Aggregate probabilities across the track, require a margin over runner-up, and combine SKU-specific weight. A high score in one frame is insufficient. Retrain from the mounted-camera domain. |
| Return to a different position | Use cabinet-boundary crossing plus shelf-specific positive delta, not the original pixel position. A shared shelf loadcell cannot determine an arbitrary destination slot. |
| Camera cannot see return | Use the unique-cart/weight fallback only when mathematically unique. For ambiguous cans, add a second camera covering the doorway/return path or add per-shelf/per-slot sensing. Do not guess. |
| Network loss | Continue the local event ledger and durable snapshot queue; apply idempotently after reconnect. Preserve the ledger and baseline across Pi restart. |
| Pi restart during session | Do not resume automatic checkout from only a session ID. Restore ledger/cart/baseline from durable state or require review/reconciliation. |
| Door closes with pending inference | Close-time barrier, bounded drain, then unresolved/review if evidence remains incomplete. Never convert uncertainty to a default SKU. |
| Camera sees product held near shelf but not removed | No boundary crossing plus no stable negative delta means no picked event. |
| Weight changes without a valid track | Record unresolved physical transition; update diagnostics, not billable cart. |

With the current camera reportedly stronger for pickup than return, automatic
returns of similarly weighted cans cannot be guaranteed from vision alone. The
most useful second camera is aimed at the cabinet threshold so both outbound and
inbound crossings are visible. If adding a camera is undesirable, the existing
two loadcell channels help only when products are assigned to separate shelves;
they do not replace visual identity for several same-weight SKUs on one shelf.

## 5. Minimal staged implementation

### Phase 0 — safety and data truth

- Keep `BLOCK_FINALIZE_ON_UNCERTAIN=true` (implemented).
- Keep source catalog, database inventory and the five model labels identical.
- Validate the configured 110/113/183/188/187 g weights with distributions
  measured on the installed shelf.
- Configure each physical shelf/loadcell and stop silently ignoring shelf 2.

### Phase 1 — record synchronized evidence, no behavior change

- Record mounted-camera MP4, monotonic detection JSON, raw UART weights, door
  events, session ID and operator ground truth.
- Extend preview/diagnostics with FPS, frame age, track ID and zones.
- Run the new decision layer in shadow mode; keep current cart behavior disabled
  for shadow events.

Repository status: the configurable single-camera ROI/GATE tracker, label
voting, short occlusion retention, direction-specific observations and optional
latest-frame capture are now implemented behind `AI_TRACKING_ENABLED=false`.
The synthetic motion tests cover one pickup, pickup then return, two same-SKU
tracks and pickup followed by disappearance away from the gate. Real ROI values
and hardware/video acceptance remain pending.

### Phase 2 — detector abstraction and latest-frame capture

- Refactor `VisionRunner` into capture plus detector worker.
- Implement `EdgeImpulseDetector` first.
- Add `NcnnDetector` only after its real output schema and model files are known.

### Phase 3 — zones, tracking and candidates

- Calibrate polygon ROIs from the real camera image.
- Add track/candidate state machines and evidence logs.
- Validate crossing direction against labeled videos before affecting a cart.

### Phase 4 — shelf-aware fusion and durable ledger

- Convert weight changes into timestamped transition IDs per shelf.
- Solve only unique SKU/quantity hypotheses.
- Persist candidate/confirmed/unresolved events and the cart atomically.
- Derive the current full temp-cart snapshot from confirmed ledger events; keep
  the current backend endpoint and WebSocket path unchanged.

### Phase 5 — close reconciliation and controlled rollout

- Add the close-time inference barrier and explicit review state in backend/app.
- Enable automatic checkout only for clean sessions.
- First enable one SKU, then distinct-weight SKUs, then similar cans, and finally
  simultaneous actions after event-level acceptance tests pass.

## 6. Real-cabinet video test matrix

For every SKU, record at least these scenarios from the final mounted camera:

- one pickup; pickup then same-position return; pickup then different-position
  return;
- hand enters without taking anything; product is shown/held but remains inside;
- fast pickup and return; slow action; prolonged hand occlusion;
- two identical products; two different products; overlapping products;
- similar-package and Vinamilk confusion cases;
- door closes while inference is pending;
- network disconnected/reconnected and Pi process restart mid-session.

Ground truth should be event-level: timestamp, direction, SKU, quantity, shelf
and whether the item is outside at door close. Evaluate event precision/recall,
SKU confusion, duplicate rate, missed return rate, pickup-to-app latency and
close-to-decision latency. The release acceptance rule must be zero automatic
charges in insufficient-evidence test cases; unresolved sessions are preferable
to false billing.

## 7. Data required before safe tracking implementation

The repository is not sufficient to choose geometric or timing thresholds. The
following concrete inputs are required:

1. One full-resolution still from the final C270 mount, annotated with each
   shelf's inside region, cabinet threshold/exit gate and outside direction.
2. 10–20 representative videos from that mount, including pickup, return,
   occlusion, rapid action and two-product cases.
3. Synchronized raw UART/door logs for those videos.
4. Actual camera resolution/FPS and measured p50/p95 inference time for the
   `.eim` and each candidate YOLO/NCNN model.
5. For YOLO/NCNN: label file, input size, raw or decoded output schema, confidence
   and NMS settings, plus one sample output. No adapter can be written reliably
   from the phrase “YOLO/NCNN” alone.
6. Physical product-to-shelf/slot layout and which HX711/loadcell measures each
   location.
7. Twenty or more stable weight samples per SKU/unit and representative pairs.
8. The desired operator/user flow for a session that requires review.

Until those inputs exist, implementing pixel zones or a confirmation threshold
would encode guesses into billing logic. The safe change made now is limited to
preventing unresolved events from being finalized automatically.
