# Shelf 2: Nabati and Pocky only (TH Milk removed)

Shelf 2 now contains only Nabati x1 and Pocky x1. TH Milk is no longer an
expected SKU, seed quantity or product zone. Shelf 1 remains Milo x2 / Pepsi x2.
The model's five labels and shared historical product catalog are unchanged;
TH has no default Pi shelf assignment and is not installed in demo cabinets.
Cameras, calibration/tolerances, fusion, durable delivery and payments are unchanged.

## Canonical refill/reference layout

| Shelf | SKU | Refill quantity | Existing unit weight |
| --- | --- | ---: | ---: |
| shelf_1 | milo_180ml | 2 | 190 g |
| shelf_1 | pepsi_can_330ml | 2 | 335 g |
| shelf_2 | pocky_strawberry_38g | 1 | 48 g |
| shelf_2 | nabati_cheese_50g | 1 | 52 g |

Shelf_2's derived reference weight is `1*48 + 1*52 = 100 g`.
Shelf_1 remains `2*190 + 2*335 = 1050 g`.
`shelf_config.py` derives these from current product calibration; the example JSON
contains no explicit weight override. These totals are reference data, not a new
loadcell acceptance rule or an unlock condition. Baseline still compares vision
against **current backend stock** for each session, allowing depletion after purchases.

The seed script uses `demo_products_for_cabinet()` for the four-SKU layout.
`--remove-uninstalled CAB-DEMO-001` removes retired stock/slots without changing
remaining quantities, prices or calibration. It records a `demo_reconfigure`
inventory movement and retains product/order/session/movement history.
It refuses every nonterminal session (including pending checkout), is idempotent,
and does not modify another cabinet. `--inventory-only` remains an explicit full
refill alternative, not the recommended removal-only deployment step.

## Pi deployment: merge runtime layout, preserve custom ROI

Finish any shopping/pending-checkout session first. Prepare physical stock exactly
as shown above. Stop the gateway between sessions. If systemd owns it:

```bash
sudo systemctl stop smart-vending-pi-gateway.service
cd ~/smart-vending-v2
git pull --ff-only
```

Substitute your Pi clone directory if different. For a foreground gateway, stop
that process instead of the service. Preserve the existing `.env` and its configured
`SHELF_CONFIG_PATH`. For the usual `edge/pi_gateway/shelf_config.json`:

```bash
cp -p -i edge/pi_gateway/shelf_config.json edge/pi_gateway/shelf_config.json.before-remove-th
nano edge/pi_gateway/shelf_config.json
```

Keep shelf_1 unchanged. Update the existing `shelves.shelf_2` keys:

```json
"shelf_2": {
  "expected_skus": ["nabati_cheese_50g", "pocky_strawberry_38g"],
  "initial_quantities": {
    "pocky_strawberry_38g": 1,
    "nabati_cheese_50g": 1
  }
}
```

This snippet is **not a complete config**: remove the product zone whose
`sku_id` is `th_true_milk_110ml`, keeping the Nabati/Pocky polygons and shelf ROI.
Preserve top-level `transition_roi` / `gate_roi`, metadata and camera settings;
keep `ACTIVE_SHELVES=shelf_1,shelf_2`. Remove shelf_2's explicit
`expected_initial_weight_g` override, if present, so the loader derives 100 g
from calibration. Do not overwrite the runtime file with
`shelf_config.example.json`. If no runtime file exists, use the existing deployment
setup procedure; this layout update does not fabricate new ROIs.

Validate the merged file without opening cameras or starting the gateway/model:

```bash
source .venv/bin/activate
python -m json.tool edge/pi_gateway/shelf_config.json >/dev/null
cd edge/pi_gateway
python -c 'from shelf_config import ShelfConfiguration; s=ShelfConfiguration.from_json_file("shelf_config.json"); print({k: (v.initial_quantities, v.expected_initial_weight_g) for k,v in s.shelves.items()})'
```

Expected reference output includes shelf_1 = 1050.0 and shelf_2 = 100.0 with the
quantities above. Use the actual runtime path if `SHELF_CONFIG_PATH` differs.

## Backend removal: actual backend host and working directory

The code update does **not** change the live database automatically. After pulling
on the backend host, and only after TH is physically removed and no nonterminal
session exists, run from the backend working directory (important for relative
SQLite database configuration):

```bash
cd /Users/thanhhoa/Documents/Backend/backend
../.venv313/bin/python ../scripts/seed_demo.py --remove-uninstalled CAB-DEMO-001
```

Expected output (dictionary order can vary):

```text
Demo layout updated: CAB-DEMO-001 removed=['th_true_milk_110ml']; remaining stock unchanged
```

An active-session refusal is intentional: resolve/finish that session through the
existing workflow and retry later, never bypass the guard or delete its ledger.
Restart the backend using its normal runner to load the updated checked-in catalog.
Do not run a broader full-account seed, reset a database, or refill between customers.
If you intentionally refill all four products to the table quantities, the existing
`--inventory-only CAB-DEMO-001` command will remove TH stock/slots as well.

## Start and check the new session baseline

After runtime config, backend stock and physical refill agree, restart the Pi's
normal runner. For systemd:

```bash
sudo systemctl start smart-vending-pi-gateway.service
sudo journalctl -u smart-vending-pi-gateway.service -f
```

Expected initial-refill baseline logs (key order can vary):

```text
BASELINE_INVENTORY_MATCH session=... shelf=shelf_1 detected={'milo_180ml': 2, 'pepsi_can_330ml': 2} backend={'milo_180ml': 2, 'pepsi_can_330ml': 2}
BASELINE_INVENTORY_MATCH session=... shelf=shelf_2 detected={'pocky_strawberry_38g': 1, 'nabati_cheese_50g': 1} backend={'pocky_strawberry_38g': 1, 'nabati_cheese_50g': 1}
```

Both active shelves must be stable and match before the existing unlock flow
continues. A camera still detecting two Pocky against backend quantity one must
log `BASELINE_INVENTORY_MISMATCH`, retry baseline and keep unlock blocked.
No interaction/cart event is fabricated by baseline initialization.
TH false-positive detections remain unexpected evidence, not a silently accepted
product or a weight-only fallback. Old persisted baselines are not rewritten:
complete the old session and start a new one after deploying the layout.
