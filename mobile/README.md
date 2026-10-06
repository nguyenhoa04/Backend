# Smart Vending Flutter App

Flutter mobile client for the Smart Vending graduation project.

## Features

- JWT user login, registration, refresh, and logout
- wallet balance and mock top-up
- QR access token generation
- live shopping session status
- order history and order detail
- profile and sign out

## Backend Flow

The app targets the hardened FastAPI API under `/api/v1`.

Auth endpoints used:

- `POST /auth/register`
- `POST /auth/login`
- `POST /auth/refresh`
- `POST /auth/logout`
- `GET /auth/me`

Feature endpoints used:

- `GET /wallets/users/{user_id}`
- `POST /wallets/users/{user_id}`
- `POST /wallets/users/{user_id}/topup`
- `GET /wallets/{wallet_id}/transactions`
- `POST /sessions/request-unlock`
- `GET /sessions/me/current`
- `GET /sessions/{session_id}`
- `GET /device-telemetry/sessions/{session_id}/temp-cart`
- `GET /orders/me`
- `GET /orders/{order_id}`
- `GET /orders/by-session/{session_id}`

The app sends `Authorization: Bearer <access_token>` for user-facing APIs. It no longer uses `X-User-Id` for user identity.

Access and refresh tokens are stored with `flutter_secure_storage`, with a temp-file fallback for local desktop demos where secure storage is not configured. Passwords are never stored.

If an authenticated request receives `401`, the API client calls `/auth/refresh`, stores the rotated token pair, and retries the original request once. If refresh fails, local tokens are cleared and the user must log in again.

Mutation requests that require idempotency send one generated `Idempotency-Key` per user action:

- wallet top-up
- cabinet unlock requests after scanning the static QR attached to a cabinet. The backend derives the user from the bearer token.
- demo payment/refund/finalize flows when used

## Prerequisites

- Flutter 3.24+ or newer
- Dart SDK matching the Flutter version
- a running FastAPI backend

## Configure Backend

Pass the API base URL at run time so the phone/emulator can reach the backend without editing source files:

Typical examples:

- Android emulator:
  `flutter run --dart-define=BASE_URL=http://10.0.2.2:8000`
- iOS simulator:
  `flutter run --dart-define=BASE_URL=http://127.0.0.1:8000`
- physical device:
  `flutter run --dart-define=BASE_URL=http://<your-lan-ip>:8000`

For a physical device, start the FastAPI backend on all interfaces:

```bash
make run
```

On this machine, the current LAN IP is `192.168.0.102`, so the matching command is:

```bash
flutter run --dart-define=BASE_URL=http://192.168.0.102:8000
```

For iPhone, allow the **Local Network** permission when prompted. If you denied
it, enable Smart Vending under **Settings > Privacy & Security > Local Network**.
After changing `ios/Runner/Info.plist`, stop the app and run `flutter run` again;
hot reload does not update iOS permissions.

If login reports a connection error with no HTTP status, open
`http://<your-lan-ip>:8000/health` in the phone's browser. It should return
`{"status":"healthy"}`. Keep the phone and backend on the same Wi-Fi network,
check the Mac's current LAN IP, and check firewall or Wi-Fi client isolation if
the browser cannot reach it. A successful browser check confirms reachability;
the app still needs its own Local Network permission.

## Install and Run

```bash
flutter pub get
flutter run
```

Optional checks:

```bash
flutter analyze
flutter test
```

## Manual Test Checklist

1. Start the FastAPI backend.
2. Open the Flutter app and set the backend URL if needed.
3. Register or log in.
4. Confirm the profile loads from `/auth/me`.
5. View wallet balance.
6. Top up the wallet and verify a transaction appears.
7. Scan the static QR attached to a cabinet and confirm the app creates an authorized session.
8. Let the Raspberry Pi/backend flow unlock the cabinet, then view current session status from `/sessions/me/current`.
9. View order history and open an order detail.
10. Logout and confirm protected screens redirect to login or fail cleanly.

## Demo Notes

- register a fresh user if you want a clean demo account
- create or top up the wallet before starting the QR flow
- the app reads the cabinet code from the static QR and calls `/sessions/request-unlock`; the Raspberry Pi then receives the pending unlock request
- pull to refresh is supported on wallet, sessions, orders, and profile screens
