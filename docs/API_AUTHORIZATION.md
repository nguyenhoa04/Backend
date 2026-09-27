# API authorization and ownership

The API enforces authentication and ownership at the route boundary before an
idempotency record or business record is written. The production default is
cabinet-bound device authentication.

## Identities

| Identity | Authentication | Intended scope |
| --- | --- | --- |
| Guest | None | Health, registration, login, token refresh/logout, registration-QR validation |
| Customer | `Authorization: Bearer <JWT>` | Own profile, wallet, QR tokens, sessions, cart, orders, and payments |
| Operator | `Authorization: Bearer <JWT>` | Read operational cabinet, session, event, telemetry, order, and wallet data |
| Admin | `Authorization: Bearer <JWT>` | All staff reads plus cabinet setup, credential rotation, inventory refill, user administration, wallet administration, and refunds |
| Cabinet device | `X-Device-Code` and `X-Device-Key` | Device ingestion and session finalization for the one cabinet bound to the credentials |

## Route policy

| Route group | Guest | Customer | Operator | Admin | Cabinet device |
| --- | --- | --- | --- | --- | --- |
| `/`, `/health` | Allow | Allow | Allow | Allow | Allow |
| `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout` | Allow | Allow | Allow | Allow | — |
| `POST /users`, `POST /users/login` (legacy compatibility) | Allow | Allow | Allow | Allow | — |
| `GET /auth/me` | — | Own | Own | Own | — |
| `GET /users` | — | — | — | Allow | — |
| `GET /users/{user_id}` | — | Own | Own only | Own or any user | — |
| Admin user management | — | — | — | Read/write | — |
| Cabinet list/detail | — | — | Read | Read | — |
| Cabinet create/credential rotation | — | — | — | Write | — |
| Cabinet product catalog | — | Read | Read | Read | — |
| Admin inventory/refill/refill logs | — | — | — | Read/write | — |
| Admin inventory movement audit | — | — | — | Read | — |
| Admin product catalog | — | — | — | Read/write | — |
| Wallet read/ledger | — | Own | Read | Read | — |
| Wallet create/top-up | — | Own | — | Any user | — |
| QR access token generate | — | Own | Own | Own or any user | — |
| QR access token validate/read | — | Own | Read | Read | — |
| Session open/request unlock/current | — | Own | Own | Own | — |
| Session list and cart snapshots | — | — | Read | Read | — |
| Session detail | — | Own | Read | Read | — |
| Order create from session | — | Own session | — | — | — |
| Order detail/by-session | — | Own | Read | Read | — |
| Order list | — | — | Read | Read | — |
| Pay order | — | Own | — | — | — |
| Refund order | — | — | — | Write | — |
| Device event/telemetry writes | — | — | — | — | Bound cabinet only |
| Session finalize-cart/from-QR and pending unlock | — | — | — | — | Bound cabinet only |
| Device event/raw telemetry/live-cache reads | — | — | Read | Read | — |
| Latest cabinet telemetry | — | Read | Read | Read | — |
| Session temporary cart | — | Own | Read | Read | — |
| `/registration-qr/validate` | Allow | Allow | Allow | Allow | — |

`401 Unauthorized` means credentials are missing, invalid, expired, or do not
identify a cabinet. `403 Forbidden` means the identity is valid but lacks the
required role or does not own the requested resource. `409 Conflict` is used
when valid device credentials are presented for a different cabinet.

## Device credential policy

Each cabinet has a unique `device_code` and a hash of its device API key. The
plain key is returned only when an admin rotates credentials. Pi-facing calls
must send both headers:

```text
X-Device-Code: PI-CAB-DEMO-001
X-Device-Key: <cabinet-specific-secret>
```

`ALLOW_LEGACY_SHARED_DEVICE_KEY` defaults to `false`. Setting it to `true`
temporarily restores the old global `PI_SHARED_API_KEY` behavior for legacy
local tests. Do not enable it in a deployed environment because a shared key
cannot prove which cabinet sent a request.

## Ownership timing

Ownership and cabinet-binding checks run before idempotency lookup and before
service mutations for order creation, wallet payment, refunds, QR validation,
device events, and cart finalization. Reusing another user's idempotency key
therefore cannot reveal a cached response or trigger a write.
