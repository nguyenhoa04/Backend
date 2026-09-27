#!/usr/bin/env python3
"""
mock_pi_simulator.py
====================
Simulates Raspberry Pi behaviour during a full vending session WITHOUT
real hardware. Communicates with the real FastAPI backend so the Flutter
app can see every state transition live (polling every 5 s).

Flow simulated
--------------
  1.  Login with demo user credentials
  2.  Generate a fresh QR token  (POST /qr-access/generate)
  3.  Create a shopping session  (POST /sessions/from-qr)  → status: authorized
  4.  Send UNLOCK_SENT event     → status: unlocked
  5.  Send DOOR_OPENED event     → status: shopping
  6.  Interactive pick / put-back loop (updates temp_cart in memory)
  7.  Send DOOR_CLOSED event     → status: pending_checkout
  8.  Send CART_READY event
  9.  POST /sessions/{id}/finalize-cart   → status: completed
  10. Show final order summary

Usage
-----
  python mock_pi_simulator.py
  python mock_pi_simulator.py --email demo.user@example.com --password demopass --cabinet CAB-DEMO-001
  python mock_pi_simulator.py --auto   # run the canned scenario without prompts

Requirements:  pip install requests
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from decimal import Decimal
from typing import Any

try:
    import requests as _http_lib

    _USE_REQUESTS = True
except ImportError:
    try:
        import httpx as _http_lib

        _USE_REQUESTS = False
    except ImportError:
        sys.exit("❌  Neither requests nor httpx is installed.")

# ─────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────

BASE_URL      = "http://127.0.0.1:8000/api/v1"
# PI_SHARED_API_KEY from .env (matches seeds/seed_demo.py per-cabinet key)
DEFAULT_EMAIL    = "demo.user@example.com"
DEFAULT_PASSWORD = "StrongPass123"         # seed: StrongPass123
DEFAULT_CABINET  = "CAB-DEMO-001"

# Device metadata the Pi would report
PI_DEVICE_TYPE = "raspberry_pi"
_ACCESS_TOKEN: str | None = None

# ─────────────────────────────────────────────
# Mock product catalog (mirrors product_catalog.py)
# ─────────────────────────────────────────────

PRODUCTS: list[dict] = [
    {"sku": "milo",                "ai_class": "milo",                "name": "Milo",                "unit_price": 12_000, "unit_weight_grams": 110},
    {"sku": "th_milk",             "ai_class": "th_milk",             "name": "TH Milk",             "unit_price": 12_000, "unit_weight_grams": 113},
    {"sku": "ovaltine",            "ai_class": "ovaltine",            "name": "Ovaltine",            "unit_price": 12_000, "unit_weight_grams": 183},
    {"sku": "vinamilk_chocolate",  "ai_class": "vinamilk_chocolate",  "name": "Vinamilk Chocolate",  "unit_price": 12_000, "unit_weight_grams": 188},
    {"sku": "vinamilk_less_sugar", "ai_class": "vinamilk_less_sugar", "name": "Vinamilk Less Sugar", "unit_price": 12_000, "unit_weight_grams": 187},
]


# ─────────────────────────────────────────────
# HTTP helpers
# ─────────────────────────────────────────────

def _device_code(cabinet_code: str) -> str:
    return f"PI-{cabinet_code}"


def _device_key(cabinet_code: str) -> str:
    return f"demo-key-{cabinet_code.lower()}"


def _pi_headers(cabinet_code: str) -> dict[str, str]:
    # deps.py get_current_device_cabinet() reads X-Device-Code + X-Device-Key
    # seed_demo.py: device_code = "PI-{cabinet_code}", key = "demo-key-{cabinet_code.lower()}"
    return {
        "X-Device-Code": _device_code(cabinet_code),      # e.g. PI-CAB-DEMO-001
        "X-Device-Key":  _device_key(cabinet_code),       # e.g. demo-key-cab-demo-001
        "Content-Type": "application/json",
    }


def _user_headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if _ACCESS_TOKEN:
        headers["Authorization"] = f"Bearer {_ACCESS_TOKEN}"
    return headers


def _request_headers(*, use_pi_auth: bool, cabinet_code: str, path: str) -> dict[str, str]:
    headers = _pi_headers(cabinet_code) if use_pi_auth else _user_headers()
    normalized_path = path.strip("/").replace("/", "-") or "root"
    headers["Idempotency-Key"] = f"mock-{normalized_path}-{time.time_ns()}"
    return headers


def _post(path: str, body: dict, *, use_pi_auth: bool = False, cabinet_code: str = DEFAULT_CABINET) -> dict:
    headers = _request_headers(
        use_pi_auth=use_pi_auth,
        cabinet_code=cabinet_code,
        path=path,
    )
    if _USE_REQUESTS:
        r = _http_lib.post(f"{BASE_URL}{path}", json=body, headers=headers, timeout=10)
        ok_response = r.ok
        response_text = r.text
    else:
        r = _http_lib.post(f"{BASE_URL}{path}", json=body, headers=headers, timeout=10)
        ok_response = r.is_success
        response_text = r.text
    if not ok_response:
        raise RuntimeError(f"POST {path} → {r.status_code}: {response_text[:300]}")
    return r.json()


def _post_raw(
    path: str,
    body: dict,
    *,
    use_pi_auth: bool = False,
    cabinet_code: str = DEFAULT_CABINET,
) -> tuple[dict, int]:
    """Like _post but returns (json, status_code) without raising on 4xx."""
    headers = _request_headers(
        use_pi_auth=use_pi_auth,
        cabinet_code=cabinet_code,
        path=path,
    )
    r = _http_lib.post(f"{BASE_URL}{path}", json=body, headers=headers, timeout=10)
    return r.json(), r.status_code


def _get(path: str, params: dict | None = None) -> dict:
    r = _http_lib.get(
        f"{BASE_URL}{path}",
        params=params,
        headers=_user_headers(),
        timeout=10,
    )
    ok_response = r.ok if _USE_REQUESTS else r.is_success
    if not ok_response:
        raise RuntimeError(f"GET {path} → {r.status_code}: {r.text[:300]}")
    return r.json()


def _find_active_session(user_id: str) -> dict | None:
    """Return the authenticated user's current non-terminal session."""
    data = _get("/sessions/me/current")
    session = data.get("session")
    if not session or session.get("user_id") != user_id:
        return None
    if session.get("status") in ("completed", "cancelled", "failed"):
        return None
    return session


# ─────────────────────────────────────────────
# TempCart (in-memory only)
# ─────────────────────────────────────────────

class TempCart:
    def __init__(self) -> None:
        self._items: dict[str, dict] = {}

    def add(self, product: dict, qty: int = 1) -> None:
        sku = product["sku"]
        if sku in self._items:
            self._items[sku]["quantity"] += qty
        else:
            self._items[sku] = {**product, "quantity": qty}

    def remove(self, sku: str, qty: int = 1) -> bool:
        if sku not in self._items:
            return False
        self._items[sku]["quantity"] -= qty
        if self._items[sku]["quantity"] <= 0:
            del self._items[sku]
        return True

    def total(self) -> int:
        return sum(v["unit_price"] * v["quantity"] for v in self._items.values())

    def is_empty(self) -> bool:
        return len(self._items) == 0

    def print_receipt(self) -> None:
        print("\n" + "─" * 46)
        print("  🛒  TEMP CART")
        print("─" * 46)
        if self.is_empty():
            print("  (empty)")
        else:
            for v in self._items.values():
                line = v["unit_price"] * v["quantity"]
                print(f"  {v['name']:<24} ×{v['quantity']}  {line:>10,} VND")
        print("─" * 46)
        print(f"  TOTAL:  {self.total():>32,} VND")
        print("─" * 46 + "\n")

    def to_finalize_items(self) -> list[dict]:
        return [
            {
                "sku": v["sku"],
                "name": v["name"],
                "unit_price": str(v["unit_price"]),
                "quantity": v["quantity"],
            }
            for v in self._items.values()
        ]

    def to_telemetry_items(self) -> list[dict]:
        return [
            {
                "sku": v["sku"],
                "name": v["name"],
                "unit_price": v["unit_price"],
                "unit_weight_grams": v["unit_weight_grams"],
                "quantity": v["quantity"],
            }
            for v in self._items.values()
        ]


# ─────────────────────────────────────────────
# Pretty printers
# ─────────────────────────────────────────────

COLORS = {
    "green":  "\033[92m",
    "yellow": "\033[93m",
    "red":    "\033[91m",
    "blue":   "\033[94m",
    "cyan":   "\033[96m",
    "bold":   "\033[1m",
    "reset":  "\033[0m",
}


def c(text: str, color: str) -> str:
    return f"{COLORS.get(color, '')}{text}{COLORS['reset']}"


def step(n: int, msg: str) -> None:
    print(f"\n{c(f'[STEP {n}]', 'cyan')} {c(msg, 'bold')}")


def info(msg: str) -> None:
    print(f"  {c('ℹ', 'blue')}  {msg}")


def ok(msg: str) -> None:
    print(f"  {c('✅', 'green')} {msg}")


def warn(msg: str) -> None:
    print(f"  {c('⚠️', 'yellow')}  {msg}")


def session_status_line(session: dict) -> str:
    status = session.get("status", "?").upper()
    amount = float(session.get("total_amount", 0))
    return f"Status: {c(status, 'yellow')}  |  Total: {c(f'{amount:,.0f} VND', 'green')}"


def pause(secs: float = 2.0, msg: str = "") -> None:
    if msg:
        info(msg)
    time.sleep(secs)


# ─────────────────────────────────────────────
# Simulator steps
# ─────────────────────────────────────────────

def do_login(email: str, password: str) -> dict:
    global _ACCESS_TOKEN
    step(1, f"Logging in as {email} …")
    login = _post("/auth/login", {"email": email, "password": password})
    _ACCESS_TOKEN = login["access_token"]
    user = login["user"]
    ok(f"Logged in  →  user_id={user['id']}")
    return user


def do_generate_qr(user_id: str, cabinet_code: str) -> str | None:
    """Generate a fresh QR token. Returns None if an active token already exists
    (caller should skip QR and reuse the existing active session)."""
    step(2, f"Generating QR token for cabinet {cabinet_code} …")
    data, code = _post_raw("/qr-access/generate", {"user_id": user_id, "cabinet_code": cabinet_code})

    if code == 409:
        warn("Active QR token (or session) already exists — skipping QR generation")
        info("Will reuse the existing active shopping session")
        return None

    if code >= 400:
        raise RuntimeError(f"POST /qr-access/generate → {code}: {data}")

    token = data["token"]
    ok(f"QR token: {token[:20]}…")
    return token


def ensure_wallet_and_balance(user_id: str, required_amount: int) -> dict:
    step(2, "Ensuring wallet exists and has enough balance …")

    wallet_data, wallet_code = _post_raw(
        f"/wallets/users/{user_id}",
        {"currency": "VND"},
        use_pi_auth=False,
    )
    if wallet_code == 409:
        # Extremely defensive fallback if the backend ever changes POST semantics.
        wallet = _get(f"/wallets/users/{user_id}")
    elif wallet_code in (200, 201):
        wallet = wallet_data
    else:
        wallet = _get(f"/wallets/users/{user_id}")

    balance = int(Decimal(str(wallet["balance"])))
    if balance >= required_amount:
        ok(f"Wallet ready with balance {balance:,.0f} VND")
        return wallet

    topup_amount = required_amount - balance
    info(f"Topping up wallet by {topup_amount:,.0f} VND")
    topup = _post(
        f"/wallets/users/{user_id}/topup",
        {
            "amount": str(topup_amount),
            "description": "Mock Pi simulator top-up",
        },
    )
    wallet = topup["wallet"]
    ok(f"Wallet balance after top-up: {float(wallet['balance']):,.0f} VND")
    return wallet


def do_create_session(token: str | None, cabinet_code: str, user_id: str) -> dict:
    step(3, "Pi scans QR → creating shopping session …")

    if token is not None:
        body = {"token": token, "cabinet_code": cabinet_code}
        data, code = _post_raw("/sessions/from-qr", body, use_pi_auth=True, cabinet_code=cabinet_code)
    else:
        code = 409   # skip, go straight to reuse
        data = {"detail": "active shopping session"}

    if code == 409 and "active" in data.get("detail", "").lower():
        warn("User already has an active session — reusing it for this demo run")
        existing = _find_active_session(user_id)
        if not existing:
            raise RuntimeError("Could not find the existing active session via GET /sessions/me/current")
        ok(f"Reusing session: {existing['session_code']}  (status: {existing['status'].upper()})")
        info(session_status_line(existing))
        return existing

    if code >= 400:
        raise RuntimeError(f"POST /sessions/from-qr → {code}: {data}")

    ok(f"Session created: {data['session_code']}")
    info(session_status_line(data))
    info("📱 Flutter app will now show this session in AUTHORIZED state")
    return data


def do_device_event(
    session: dict,
    event_type: str,
    payload_json: dict | None = None,
    *,
    label: str = "",
    cabinet_code: str = DEFAULT_CABINET,
) -> None:
    body: dict[str, Any] = {
        "cabinet_id": session["cabinet_id"],
        "session_id": session["id"],
        "device_type": PI_DEVICE_TYPE,
        "device_code": _device_code(cabinet_code),
        "event_type": event_type,
    }
    if payload_json:
        body["payload_json"] = payload_json

    _post("/device-events", body, use_pi_auth=True, cabinet_code=cabinet_code)
    ok(f"Device event sent: {c(event_type, 'cyan')}" + (f"  ({label})" if label else ""))


def do_push_temp_cart(session: dict, cart: TempCart, cabinet_code: str) -> None:
    items = cart.to_telemetry_items()
    _post(
        "/device-telemetry/temp-cart",
        {
            "session_id": session["id"],
            "snapshot_version": f"mock-{time.time_ns()}",
            "total_quantity": sum(item["quantity"] for item in items),
            "items": items,
        },
        use_pi_auth=True,
        cabinet_code=cabinet_code,
    )
    info("Live cart snapshot sent to backend")


def do_interactive_shopping(
    session: dict,
    cart: TempCart,
    auto: bool,
    cabinet_code: str,
) -> None:
    """Interactive pick/put-back loop or canned scenario in auto mode."""

    if auto:
        _run_auto_scenario(session, cart, cabinet_code)
        return

    print(f"""
{c('Available products:', 'bold')}
{ chr(10).join(f"  {i+1}. {p['name']:<24} {p['unit_price']:>10,} VND  ({p['unit_weight_grams']}g)" for i, p in enumerate(PRODUCTS)) }

{c('Commands:', 'bold')}
  p <number>     — pick up item         (e.g.  p 1)
  p <number> <n> — pick up N items      (e.g.  p 1 2)
  r <number>     — put back item        (e.g.  r 1)
  cart           — print current cart
  done           — close door & checkout
  quit           — cancel & exit
""")

    while True:
        try:
            raw = input(c("Pi> ", "cyan")).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(0)

        if not raw:
            continue

        parts = raw.split()
        cmd = parts[0]

        if cmd == "done":
            break

        elif cmd == "quit":
            print(c("Session cancelled.", "red"))
            sys.exit(0)

        elif cmd == "cart":
            cart.print_receipt()

        elif cmd == "p" and len(parts) >= 2:
            try:
                idx = int(parts[1]) - 1
                qty = int(parts[2]) if len(parts) >= 3 else 1
                if 0 <= idx < len(PRODUCTS):
                    product = PRODUCTS[idx]
                    cart.add(product, qty)
                    do_push_temp_cart(session, cart, cabinet_code)
                    ok(f"Picked up {c(product['name'], 'green')} ×{qty}")
                    info(f"Cart total: {cart.total():,} VND")
                else:
                    warn("Invalid product number")
            except (ValueError, IndexError):
                warn("Usage: p <number> [quantity]")

        elif cmd == "r" and len(parts) >= 2:
            try:
                idx = int(parts[1]) - 1
                qty = int(parts[2]) if len(parts) >= 3 else 1
                if 0 <= idx < len(PRODUCTS):
                    sku = PRODUCTS[idx]["sku"]
                    if cart.remove(sku, qty):
                        do_push_temp_cart(session, cart, cabinet_code)
                        ok(f"Put back {c(PRODUCTS[idx]['name'], 'yellow')} ×{qty}")
                        info(f"Cart total: {cart.total():,} VND")
                    else:
                        warn(f"{PRODUCTS[idx]['name']} is not in your cart — ignored")
                else:
                    warn("Invalid product number")
            except (ValueError, IndexError):
                warn("Usage: r <number> [quantity]")

        else:
            warn("Unknown command. Type 'done' to checkout or 'quit' to cancel.")


def _run_auto_scenario(session: dict, cart: TempCart, cabinet_code: str) -> None:
    """Run a product TAKE/RETURN scenario and publish every live cart state."""
    scenarios = [
        ("pick", "milo", 1),
        ("pick", "ovaltine", 1),
        ("pick", "vinamilk_chocolate", 1),
        ("putback", "ovaltine", 1),
    ]

    print(c("\n[AUTO MODE] Running canned scenario:", "cyan"))
    for action, sku, qty in scenarios:
        product = next(p for p in PRODUCTS if p["sku"] == sku)
        pause(2.0)
        if action == "pick":
            cart.add(product, qty)
            ok(f"AUTO: Picked up {c(product['name'], 'green')} ×{qty}")
        else:
            cart.remove(sku, qty)
            warn(f"AUTO: Put back {c(product['name'], 'yellow')} ×{qty}")
        do_push_temp_cart(session, cart, cabinet_code)
        info(f"Cart: {cart.total():,} VND")

    cart.print_receipt()


def do_finalize(session: dict, cart: TempCart, cabinet_code: str) -> dict:
    session_id = session["id"]

    step(7, "Sending CART_READY event …")
    # cart_ready may already exist for reused sessions — ignore 409
    body_evt: dict[str, Any] = {
        "cabinet_id": session["cabinet_id"],
        "session_id": session_id,
        "device_type": PI_DEVICE_TYPE,
        "device_code": _device_code(cabinet_code),
        "event_type": "cart_ready",
    }
    evt_data, evt_code = _post_raw(
        "/device-events",
        body_evt,
        use_pi_auth=True,
        cabinet_code=cabinet_code,
    )
    if evt_code in (200, 201):
        ok("Device event sent: cart_ready")
    elif evt_code == 409:
        info("cart_ready already recorded for this session — continuing")
    else:
        raise RuntimeError(f"POST /device-events → {evt_code}: {evt_data}")

    step(8, "Submitting final cart to backend (finalize-cart) …")
    items = cart.to_finalize_items()
    payload = {
        "items": items,
        "source": "raspberry_pi_weight_mock",
        "confidence": 0.95,
        "note": "Mock Pi simulation",
    }
    data, code = _post_raw(
        f"/sessions/{session_id}/finalize-cart",
        payload,
        use_pi_auth=True,
        cabinet_code=cabinet_code,
    )

    if code == 409 and "order already exists" in data.get("detail", "").lower():
        warn("Order already exists for this session — fetching existing order …")
        existing_order = _get(f"/orders/by-session/{session_id}")
        existing_session = _get(f"/sessions/{session_id}")
        ok("Existing order found for this session")
        info(session_status_line(existing_session))
        info(f"Order code: {c(existing_order['order_code'], 'bold')}")
        amt = f"{float(existing_order['final_amount']):,.0f} VND"
        info(f"Final amount: {c(amt, 'green')}")
        return {"session": existing_session, "order": existing_order}

    if code >= 400:
        raise RuntimeError(f"POST /sessions/{session_id}/finalize-cart → {code}: {data}")

    ok("Cart finalised!")
    info(session_status_line(data["session"]))
    order = data["order"]
    info(f"Order code: {c(order['order_code'], 'bold')}")
    amt2 = f"{float(order['final_amount']):,.0f} VND"
    info(f"Final amount: {c(amt2, 'green')}")
    info(f"Payment status: {order['payment_status'].upper()}")
    return data


def do_pay_order(order: dict, user_id: str) -> dict:
    required_amount = int(Decimal(str(order["final_amount"])))
    ensure_wallet_and_balance(user_id, required_amount)

    step(9, "Paying order from wallet …")
    payload = {"description": "Mock Pi simulator wallet payment"}
    data, code = _post_raw(f"/payments/orders/{order['id']}/pay", payload)

    if code == 409 and "already been paid" in data.get("detail", "").lower():
        warn("Order was already paid — fetching latest order state")
        paid_order = _get(f"/orders/{order['id']}")
        ok("Order already paid")
        return {"order": paid_order, "wallet_balance_after": None}

    if code >= 400:
        raise RuntimeError(f"POST /payments/orders/{order['id']}/pay → {code}: {data}")

    ok("Wallet payment completed!")
    info(f"Payment status: {data['order']['payment_status'].upper()}")
    info(f"Order status: {data['order']['status'].upper()}")
    if data.get("wallet_balance_after") is not None:
        info(
            f"Wallet balance after payment: "
            f"{float(data['wallet_balance_after']):,.0f} VND"
        )
    info("📱 Flutter app should now show COMPLETED status")
    return data


# ─────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Mock Raspberry Pi simulator for the Smart Vending Cabinet"
    )
    parser.add_argument("--email",    default=DEFAULT_EMAIL,    help="Demo user email")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="Demo user password")
    parser.add_argument("--cabinet",  default=DEFAULT_CABINET,  help="Cabinet code (e.g. CAB-DEMO-001)")
    parser.add_argument("--auto",     action="store_true",
                        help="Run canned scenario without interactive prompts")
    args = parser.parse_args()

    print(f"""
{c('═' * 54, 'cyan')}
  {c('🛒  Smart Vending Cabinet — Mock Pi Simulator', 'bold')}
{c('═' * 54, 'cyan')}
  Backend : {BASE_URL}
  Cabinet : {args.cabinet}
  Mode    : {'AUTO (canned scenario)' if args.auto else 'INTERACTIVE'}
{c('─' * 54, 'cyan')}
  Flutter app should be open and showing Session Status tab.
  It polls the backend every 5s — watch the status update!
{c('═' * 54, 'cyan')}
""")

    cart = TempCart()

    try:
        # 1. Login
        user = do_login(args.email, args.password)

        # 2. Generate QR
        token = do_generate_qr(user["id"], args.cabinet)

        # 3. Create (or reuse) session
        session = do_create_session(token, args.cabinet, user["id"])
        pause(2.5, "Waiting for Flutter app to detect state …")

        current_status = session.get("status", "authorized")

        # 4. Unlock — only if still in authorized state
        if current_status == "authorized":
            step(4, "Sending UNLOCK_SENT event …")
            do_device_event(
                session,
                "unlock_sent",
                label="cabinet unlocking",
                cabinet_code=args.cabinet,
            )
            info("📱 Flutter app will show UNLOCKED")
            pause(2.5, "Waiting for unlock …")
            current_status = "unlocked"
        else:
            info(f"Skipping unlock_sent — session already at {current_status.upper()}")

        # 5. Door open — only if not yet shopping
        if current_status in ("authorized", "unlocked"):
            step(5, "Sending DOOR_OPENED event …")
            do_device_event(
                session,
                "door_opened",
                label="door is now open",
                cabinet_code=args.cabinet,
            )
            info("📱 Flutter app will show SHOPPING")
            pause(1.5)
            current_status = "shopping"
        elif current_status == "shopping":
            info("Session already SHOPPING — skipping door_opened")
        else:
            info(f"Skipping door_opened — session at {current_status.upper()}")

        # 6. Interactive shopping (only if in shopping state)
        if current_status == "shopping":
            step(6, "Shopping phase — pick up and put back items")
            do_push_temp_cart(session, cart, args.cabinet)
            do_interactive_shopping(session, cart, args.auto, args.cabinet)
        elif args.auto:
            # Reused session already past shopping — still populate the in-memory cart
            # from the canned scenario so finalize-cart has items to submit
            warn(f"Session at {current_status.upper()} — skipping device events, "
                 "but populating mock cart for finalization")
            _run_auto_scenario(session, cart, args.cabinet)
        else:
            warn(f"Session status is {current_status.upper()} — skipping shopping phase")

        if cart.is_empty():
            warn("Cart is empty. Cannot finalize with zero items.")
            sys.exit(1)

        cart.print_receipt()

        # 6b+7. Door close and finalize (only if shopping)
        if current_status == "shopping":
            step(7, "Sending DOOR_CLOSED event …")
            do_device_event(
                session,
                "door_closed",
                label="customer closed the door",
                cabinet_code=args.cabinet,
            )
            info("📱 Flutter shows PENDING_CHECKOUT")
            pause(2.0, "Processing weight data …")
        elif current_status != "pending_checkout":
            warn(f"Expected shopping/pending_checkout but got {current_status.upper()}")

        # 8. Finalize
        result = do_finalize(session, cart, args.cabinet)

        # 9. Pay
        payment = do_pay_order(result["order"], user["id"])
        final_session = _get(f"/sessions/{session['id']}")
        final_order = _get(f"/orders/{result['order']['id']}")

        # Done
        print(f"""
{c('═' * 54, 'green')}
  {c('✅  SESSION COMPLETE', 'bold')}
{c('─' * 54, 'green')}
  Session : {session['session_code']}
  Order   : {final_order['order_code']}
  Total   : {float(final_order['final_amount']):,.0f} VND
  Status  : {final_session['status'].upper()}
  Payment : {final_order['payment_status'].upper()}
{c('═' * 54, 'green')}
""")

    except RuntimeError as exc:
        print(f"\n{c('❌  API ERROR:', 'red')} {exc}")
        sys.exit(1)
    except KeyboardInterrupt:
        print(f"\n{c('Interrupted by user.', 'yellow')}")
        sys.exit(0)



if __name__ == "__main__":
    main()
