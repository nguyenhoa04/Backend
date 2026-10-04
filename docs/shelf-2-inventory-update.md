# Quantity-only update: shelf_2 Pocky x1

Only the installed Pocky quantity changes from 2 to 1. Nabati stays 1, TH milk
stays 2; shelf_1 stays Milo 2 / Pepsi 2. SKU/AI labels, expected shelves, prices,
calibration weights/tolerances, cameras, ROI/product-zone geometry and all
interaction/session/payment logic are unchanged.

## Canonical refill/reference layout

| Shelf | SKU | Old quantity | New quantity | Existing unit weight |
| --- | --- | ---: | ---: | ---: |
| shelf_1 | milo_180ml | 2 | 2 | 190 g |
| shelf_1 | pepsi_can_330ml | 2 | 2 | 335 g |
| shelf_2 | pocky_strawberry_38g | 2 | 1 | 48 g |
| shelf_2 | nabati_cheese_50g | 1 | 1 | 52 g |
| shelf_2 | th_true_milk_110ml | 2 | 2 | 113 g |

Shelf_2's derived reference weight is `1*48 + 1*52 + 2*113 = 326 g`
(previously 374 g). Shelf_1 remains `2*190 + 2*335 = 1050 g`.
`shelf_config.py` derives these from current product calibration; the example JSON
contains no explicit weight override. These totals are reference data, not a new
loadcell acceptance rule or an unlock condition. Baseline still compares vision
against **current backend stock** for each session, allowing depletion after purchases.

The seed script reads `DEMO_PRODUCTS.initial_quantity`; no new seed logic is
needed. `--inventory-only CAB-DEMO-001` updates all five SKU quantities and the
existing shelf/slot mapping, refuses every nonterminal session (including pending
checkout), and does not reseed other cabinets/accounts.

## Pi deployment: merge runtime quantities, never overwrite custom ROI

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
cp -p -i edge/pi_gateway/shelf_config.json edge/pi_gateway/shelf_config.json.before-pocky-x1
nano edge/pi_gateway/shelf_config.json
```

Merge these **two `initial_quantities` dictionaries only**, under their existing
`shelves.shelf_1` / `shelves.shelf_2` entries:

```json
"shelf_1": {
  "initial_quantities": {"milo_180ml": 2, "pepsi_can_330ml": 2}
},
"shelf_2": {
  "initial_quantities": {
    "pocky_strawberry_38g": 1,
    "nabati_cheese_50g": 1,
    "th_true_milk_110ml": 2
  }
}
```

This snippet is **not a complete config**: keep `expected_skus`, `roi`, all
`product_zones`, top-level `transition_roi` / `gate_roi`, metadata and camera settings
unchanged. Do not replace entire shelf objects. If shelf_2 has an explicit
`expected_initial_weight_g` override such as 374 or 463, remove just that key so
the loader derives 326 g from calibration. Do not overwrite the runtime file with
`shelf_config.example.json`. If no runtime file exists, use the existing deployment
setup procedure; this quantity update does not define or fabricate new ROIs.

Validate the merged file without opening cameras or starting the gateway/model:

```bash
source .venv/bin/activate
python -m json.tool edge/pi_gateway/shelf_config.json >/dev/null
cd edge/pi_gateway
python -c 'from shelf_config import ShelfConfiguration; s=ShelfConfiguration.from_json_file("shelf_config.json"); print({k: (v.initial_quantities, v.expected_initial_weight_g) for k,v in s.shelves.items()})'
```

Expected reference output includes shelf_1 = 1050.0 and shelf_2 = 326.0 with the
quantities above. Use the actual runtime path if `SHELF_CONFIG_PATH` differs.

## Backend reseed: actual backend host and working directory

The code update does **not** change the live database automatically. After pulling
on the backend host, and only when the physical refill matches and no nonterminal
session exists, run from the backend working directory (important for relative
SQLite database configuration):

```bash
cd /Users/thanhhoa/Documents/Backend/backend
../.venv313/bin/python ../scripts/seed_demo.py --inventory-only CAB-DEMO-001
```

Expected output (dictionary order can vary):

```text
Demo inventory updated: CAB-DEMO-001 {'th_true_milk_110ml': 2, 'milo_180ml': 2, 'pepsi_can_330ml': 2, 'pocky_strawberry_38g': 1, 'nabati_cheese_50g': 1}
```

An active-session refusal is intentional: resolve/finish that session through the
existing workflow and retry later, never bypass the guard or delete its ledger.
Restart the backend using its normal runner to load the updated checked-in catalog.
Do not run a broader full-account seed, reset a database, or refill between customers.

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
BASELINE_INVENTORY_MATCH session=... shelf=shelf_2 detected={'pocky_strawberry_38g': 1, 'nabati_cheese_50g': 1, 'th_true_milk_110ml': 2} backend={'pocky_strawberry_38g': 1, 'nabati_cheese_50g': 1, 'th_true_milk_110ml': 2}
```

Both active shelves must be stable and match before the existing unlock flow
continues. A camera still detecting two Pocky against backend quantity one must
log `BASELINE_INVENTORY_MISMATCH`, retry baseline and keep unlock blocked.
No interaction/cart event is fabricated by baseline initialization.
