# AI + Loadcell Test Guide (historical)

> This guide described the removed `AiWeightFusion`/`StableWeightEngine`
> shortcut. It is retained only as a tombstone so old links have an explicit
> destination. Do not follow commands or architecture from older revisions of
> this file.

The old flow paired a recent AI label with a single selected load-cell delta and
could update `TempCart` without a tracked shelf-to-gate trajectory. That design
was removed because a visible label and a weight change are insufficient proof
of a pickup or return, especially for similarly weighted products.

The deleted components include:

- `edge/pi_gateway/ai_weight_fusion.py`;
- `edge/pi_gateway/stable_weight.py`;
- `edge/pi_gateway/scripts/test_ai_loadcell_live.py`;
- the direct-loadcell cart mode and its weight-only SKU matching tests.

Current setup, calibration and test instructions are in
[`sensor_fusion_architecture.md`](sensor_fusion_architecture.md). The current
pipeline requires tracked motion, shelf identity, signed stable weight evidence,
timing and catalog tolerance before a confirmed interaction can modify a cart.
