# Demo Flow Walkthrough

This document is a practical walkthrough for demoing the backend in front of an examiner or supervisor.

## Goal

Show the complete backend flow:

1. create user
2. create wallet
3. top up wallet
4. generate QR token
5. create shopping session from QR
6. send Raspberry Pi device events
7. finalize cart
8. pay order
9. confirm session completion

## Preconditions

- PostgreSQL is running
- migrations are applied
- backend server is running
- demo cabinets and device credentials are available

Recommended setup:

```bash
make migrate
make seed
make run
```

## Recommended Demo Credentials

From the seed output, note:

- cabinet code
- device code
- device key

You will use those values as environment variables when running the demo script.

## Demo Script

Run:

```bash
BASE_URL=http://127.0.0.1:8000 \
CABINET_CODE=CAB-DEMO-001 \
DEVICE_CODE=PI-CAB-DEMO-001 \
DEVICE_KEY=<cabinet-device-key> \
backend/scripts/demo_flow.sh
```

If you want to use the shared demo key instead:

```bash
BASE_URL=http://127.0.0.1:8000 \
CABINET_CODE=CAB-DEMO-001 \
PI_SHARED_API_KEY=demo-pi-key \
backend/scripts/demo_flow.sh
```

## What the Script Does

1. creates a user
2. creates a wallet
3. tops up the wallet
4. generates a QR token
5. creates a shopping session from that QR token
6. sends `unlock_sent`
7. sends `door_opened`
8. sends `door_closed`
9. sends `cart_ready`
10. finalizes the cart
11. pays the order
12. fetches the final session state

## What to Emphasize During the Demo

- QR tokens are short-lived and single-use
- Raspberry Pi is only a gateway
- device events update session state in a controlled order
- the backend creates the order from the final cart
- the backend decides payment outcome
- successful payment completes the session
- idempotency exists for retry-sensitive endpoints

## Good Checkpoints to Show

- QR token response
- shopping session response
- `cart_ready` event acceptance
- finalized order response
- payment response
- final session state showing `completed`

## Useful Backup Endpoints

If something needs manual inspection during the presentation:

- `GET /api/v1/sessions/{session_id}`
- `GET /api/v1/orders/{order_id}`
- `GET /api/v1/device-events/sessions/{session_id}`
- `GET /api/v1/qr-access/{token}`

## Notes

- `backend/scripts/demo_flow.sh` requires `jq`
- the script is intentionally curl-based so it is easy to explain live
- if you re-run the same demo quickly, use a different email or phone number
