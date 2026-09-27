# Inventory Movement Audit

Inventory movements are the immutable stock audit trail. The existing
`inventory_movements` table records the cabinet, product, stock delta, quantity
before and after the change, related session/order/refill log, actor, reference,
reason, and timestamps. This feature reads that table and does not require a
database migration.

## Admin API

`GET /api/v1/admin/inventory-movements` requires an authenticated `admin` user.
It supports these query parameters:

| Parameter | Purpose |
| --- | --- |
| `cabinet_id` | Limit results to one cabinet |
| `product_id` | Limit results to one product |
| `movement_type` | Filter values such as `opening_balance`, `refill`, or `sale` |
| `search` | Search product name/SKU, cabinet name/code, reference, or reason |
| `created_from`, `created_to` | Inclusive ISO-8601 time range |
| `offset`, `limit` | Pagination; limit is at most 100 |

The response includes the filtered record count plus total stock-in and
stock-out quantities. Stock-out is returned as a positive summary number while
each movement keeps its signed `quantity_delta`.

## Flutter admin screen

Open **Admin Dashboard → Movements** to see the full audit trail. The screen
provides:

- record, stock-in, and stock-out summary cards;
- product, SKU, cabinet, and reference search;
- cabinet, movement type, and date range filters;
- quantity before/after, actor, reference, and reason details;
- offset pagination through **Load More**.

From a cabinet detail screen, **View Inventory Movements** opens the same page
with that cabinet filter already selected.
