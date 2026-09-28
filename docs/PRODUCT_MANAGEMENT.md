# Admin Product Management

The product catalog is the source of truth for product identity, customer-facing
names, AI labels, price, unit weight, weight calibration metadata, image URL,
and availability. Migration `20260928_0013` added tolerance, mean, standard
deviation, minimum, maximum, and sample-count fields used for calibration.

## Admin API

All routes require an authenticated user whose role is `admin`.

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/admin/products` | List, search, and filter products |
| `POST` | `/api/v1/admin/products` | Create a catalog product |
| `GET` | `/api/v1/admin/products/{product_id}` | Read one product |
| `PATCH` | `/api/v1/admin/products/{product_id}` | Update fields or activate/deactivate |

The list endpoint accepts `search`, `is_active`, `offset`, and `limit`. Search
matches product name, SKU, and AI class. SKU and AI class are unique and are
normalized to lowercase.

Products are not hard-deleted because cart, order, inventory, slot, and movement
records can reference them. Set `is_active` to `false` to stop selling a product.
Inactive products remain visible to admins but are hidden from customer cabinet
catalogs and rejected by cart normalization.

When an admin changes a product SKU, name, price, or unit weight, the service also
updates the corresponding denormalized fields in current cabinet inventory. Order
and cart history keep their existing snapshots.

## Flutter admin flow

Open **Admin Dashboard → Products**. The admin can:

- search by name, SKU, or AI class;
- filter all, active, or inactive products;
- create or edit any catalog product;
- activate or deactivate a product without deleting history;
- set the Vietnamese display name, product unit, VND price, load-cell unit weight,
  AI class, calibration fields, and image URL.

Cabinet refill now treats an existing product record as authoritative. Refill
adds stock but cannot silently change its name, price, weight, or active state.
