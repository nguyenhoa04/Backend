# Edge Product-Event Tracking (historical design record)

> This document originally proposed the sensor-fusion refactor from the former
> observation-plus-weight prototype. The proposal has now been implemented with
> different final details. It must not be used as current runtime documentation.

The historical document identified the safety problems that motivated the
refactor:

- one AI frame was not a product action;
- weight alone could not safely select a SKU;
- a single selected shelf ignored other physical evidence;
- inference needed a latest-frame buffer rather than a frame FIFO;
- network and process restarts required durable local state;
- unresolved evidence had to block automatic checkout.

The implemented design now lives in:

- [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md) for the system overview;
- [`sensor_fusion_architecture.md`](sensor_fusion_architecture.md) for the
  current tracker, fusion, ledger, event, recovery and calibration behavior.

Implemented classes are `LatestFrameBuffer`, `ProductMotionTracker`,
`WeightEventDetector`, `SensorFusionEngine`, `EventLedger`,
`EdgeEventProcessor` and `BackendEventSync`. The old `AiWeightFusion` and
`StableWeightEngine` modules were removed.

Remaining work is hardware validation rather than the former proposed software
phases: calibrate the mounted C270 ROIs and both shelves, validate the deployed
five-label `.eim`, exercise difficult pickup/return cases, and define the
operator review flow for unresolved sessions.
