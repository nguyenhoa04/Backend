# Smart Vending Flutter App

Flutter mobile client for the Smart Vending graduation project.

## Features

- user login and registration
- wallet balance and mock top-up
- QR access token generation
- live shopping session status
- order history and order detail
- profile and sign out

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
.venv313/bin/uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

On this machine, the current LAN IP is `192.168.11.181`, so the matching command is:

```bash
flutter run --dart-define=BASE_URL=http://192.168.11.181:8000
```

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

## Demo Notes

- register a fresh user if you want a clean demo account
- create or top up the wallet before starting the QR flow
- the QR screen only generates the token; the backend / Raspberry Pi flow creates the shopping session after scanning
- pull to refresh is supported on wallet, sessions, orders, and profile screens
