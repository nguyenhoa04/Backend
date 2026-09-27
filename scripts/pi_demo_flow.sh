#!/usr/bin/env bash
set -euo pipefail

command -v curl >/dev/null 2>&1 || { echo "curl is required"; exit 1; }
command -v jq >/dev/null 2>&1 || { echo "jq is required"; exit 1; }

BASE_URL="${BASE_URL:-http://192.168.1.108:8000}"
USER_ID="${USER_ID:-4a8380e2-8381-4410-ad64-a3a6b9499a3f}"
USER_EMAIL="${USER_EMAIL:-demo.user@example.com}"
USER_PASSWORD="${USER_PASSWORD:-StrongPass123}"
CABINET_ID="${CABINET_ID:-2be8de05-00af-4598-93e5-8e9acd42b39a}"
CABINET_CODE="${CABINET_CODE:-CAB-DEMO-001}"
DEVICE_CODE="${DEVICE_CODE:-PI-CAB-DEMO-001}"
DEVICE_KEY="${DEVICE_KEY:-demo-key-cab-demo-001}"

RUN_ID="${RUN_ID:-$(date +%Y%m%d%H%M%S)}"
FINALIZE_IDEMPOTENCY_KEY="${FINALIZE_IDEMPOTENCY_KEY:-finalize-${RUN_ID}}"
PAY_IDEMPOTENCY_KEY="${PAY_IDEMPOTENCY_KEY:-pay-${RUN_ID}}"

active_session() {
  curl -sS "${BASE_URL}/api/v1/sessions/me/current" \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" | jq -r \
    --arg cabinet_id "${CABINET_ID}" \
    '.session
    | select(. != null and .cabinet_id == $cabinet_id)
    | .id'
}

get_session_status() {
  curl -sS "${BASE_URL}/api/v1/sessions/$1" \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" | jq -r '.status'
}

send_event() {
  local session_id="$1"
  local event="$2"
  local correlation_id="pi-${event}-${RUN_ID}"

  echo "POST /device-events -> ${event}"
  curl -sS -X POST "${BASE_URL}/api/v1/device-events" \
    -H 'Content-Type: application/json' \
    -H "X-Device-Code: ${DEVICE_CODE}" \
    -H "X-Device-Key: ${DEVICE_KEY}" \
    -d "{
      \"cabinet_id\": \"${CABINET_ID}\",
      \"session_id\": \"${session_id}\",
      \"device_type\": \"raspberry_pi\",
      \"device_code\": \"${DEVICE_CODE}\",
      \"event_type\": \"${event}\",
      \"correlation_id\": \"${correlation_id}\",
      \"payload_json\": {
        \"event\": \"${event}\",
        \"source\": \"raspberry_pi\",
        \"run_id\": \"${RUN_ID}\"
      }
    }" | jq
}

get_order_by_session() {
  local session_id="$1"
  local tmp status

  tmp="$(mktemp)"
  status="$(curl -sS -o "${tmp}" -w '%{http_code}' \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" \
    "${BASE_URL}/api/v1/orders/by-session/${session_id}")"
  if [ "${status}" = "200" ]; then
    cat "${tmp}"
    rm -f "${tmp}"
    return 0
  fi

  rm -f "${tmp}"
  return 1
}

echo "BASE_URL=${BASE_URL}"
echo "USER_ID=${USER_ID}"
echo "CABINET_CODE=${CABINET_CODE}"
echo "RUN_ID=${RUN_ID}"

AUTH_RESPONSE="$(curl -sS -X POST "${BASE_URL}/api/v1/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"${USER_EMAIL}\",\"password\":\"${USER_PASSWORD}\"}" \
  )"
ACCESS_TOKEN="$(printf '%s\n' "${AUTH_RESPONSE}" | jq -r '.access_token')"
if [ -z "${ACCESS_TOKEN}" ] || [ "${ACCESS_TOKEN}" = "null" ]; then
  echo "Could not log in ${USER_EMAIL}. Run scripts/seed_demo.py or provide valid credentials."
  exit 1
fi
USER_ID="$(printf '%s\n' "${AUTH_RESPONSE}" | jq -r '.user.id')"

SESSION_ID="$(active_session || true)"

if [ -n "${SESSION_ID:-}" ]; then
  echo "Reusing active session: ${SESSION_ID}"
else
  echo "Generating QR token..."
  TOKEN="$(curl -sS -X POST "${BASE_URL}/api/v1/qr-access/generate" \
    -H 'Content-Type: application/json' \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" \
    -d "{
      \"user_id\": \"${USER_ID}\",
      \"cabinet_code\": \"${CABINET_CODE}\"
    }" | jq -r '.token')"
  echo "TOKEN=${TOKEN}"

  echo "Creating session from QR..."
  SESSION_ID="$(curl -sS -X POST "${BASE_URL}/api/v1/sessions/from-qr" \
    -H 'Content-Type: application/json' \
    -H "X-Device-Code: ${DEVICE_CODE}" \
    -H "X-Device-Key: ${DEVICE_KEY}" \
    -d "{
      \"token\": \"${TOKEN}\",
      \"cabinet_code\": \"${CABINET_CODE}\"
    }" | jq -r '.id')"
fi

echo "SESSION_ID=${SESSION_ID}"
SESSION_STATUS="$(get_session_status "${SESSION_ID}")"
echo "SESSION_STATUS=${SESSION_STATUS}"

case "${SESSION_STATUS}" in
  authorized)
    send_event "${SESSION_ID}" unlock_sent
    send_event "${SESSION_ID}" door_opened
    send_event "${SESSION_ID}" door_closed
    send_event "${SESSION_ID}" cart_ready
    ;;
  unlocked)
    send_event "${SESSION_ID}" door_opened
    send_event "${SESSION_ID}" door_closed
    send_event "${SESSION_ID}" cart_ready
    ;;
  shopping)
    send_event "${SESSION_ID}" door_closed
    send_event "${SESSION_ID}" cart_ready
    ;;
  pending_checkout)
    echo "Session already pending checkout; skipping device-events."
    ;;
  completed)
    echo "Session already completed; skipping device-events."
    ;;
  *)
    echo "Unexpected session status: ${SESSION_STATUS}"
    exit 1
    ;;
esac

echo "Session after device-events:"
curl -sS "${BASE_URL}/api/v1/sessions/${SESSION_ID}" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" | jq

ORDER_JSON="$(get_order_by_session "${SESSION_ID}" || true)"

if [ -n "${ORDER_JSON:-}" ]; then
  echo "Order already exists for session."
else
  echo "Finalizing cart..."
  ORDER_JSON="$(curl -sS -X POST "${BASE_URL}/api/v1/sessions/${SESSION_ID}/finalize-cart" \
    -H 'Content-Type: application/json' \
    -H "X-Device-Code: ${DEVICE_CODE}" \
    -H "X-Device-Key: ${DEVICE_KEY}" \
    -H "Idempotency-Key: ${FINALIZE_IDEMPOTENCY_KEY}" \
    -d '{
      "source": "pi_camera",
      "confidence": 0.97,
      "note": "Raspberry Pi demo flow",
      "items": [
        {
          "sku": "milo",
          "name": "Milo",
          "unit_price": "12000.00",
          "quantity": 2
        },
        {
          "sku": "ovaltine",
          "name": "Ovaltine",
          "unit_price": "12000.00",
          "quantity": 1
        }
      ]
    }' | jq '.order')"
fi

ORDER_ID="$(printf '%s\n' "${ORDER_JSON}" | jq -r '.id')"
PAYMENT_STATUS="$(printf '%s\n' "${ORDER_JSON}" | jq -r '.payment_status')"

echo "ORDER_ID=${ORDER_ID}"
echo "PAYMENT_STATUS=${PAYMENT_STATUS}"

echo "Order by session:"
curl -sS "${BASE_URL}/api/v1/orders/by-session/${SESSION_ID}" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" | jq

if [ "${PAYMENT_STATUS}" != "paid" ]; then
  echo "Paying order..."
  curl -sS -X POST "${BASE_URL}/api/v1/payments/orders/${ORDER_ID}/pay" \
    -H 'Content-Type: application/json' \
    -H "Authorization: Bearer ${ACCESS_TOKEN}" \
    -H "Idempotency-Key: ${PAY_IDEMPOTENCY_KEY}" \
    -d '{
      "description": "Pi demo wallet payment"
    }' | jq
else
  echo "Order already paid; skipping payment."
fi

echo "Final session:"
curl -sS "${BASE_URL}/api/v1/sessions/${SESSION_ID}" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" | jq '{id,session_code,status,total_amount,completed_at}'

echo "Final order:"
curl -sS "${BASE_URL}/api/v1/orders/${ORDER_ID}" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" | jq '{id,order_code,status,payment_status,final_amount,updated_at}'

echo "Idempotency retry demo for payment:"
curl -sS -X POST "${BASE_URL}/api/v1/payments/orders/${ORDER_ID}/pay" \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "Idempotency-Key: ${PAY_IDEMPOTENCY_KEY}" \
  -d '{
    "description": "Pi demo wallet payment"
  }' | jq
