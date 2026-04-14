#!/usr/bin/env bash

set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
CABINET_CODE="${CABINET_CODE:-CAB-DEMO-001}"
DEVICE_CODE="${DEVICE_CODE:-PI-CAB-DEMO-001}"
DEVICE_KEY="${DEVICE_KEY:-}"
PI_SHARED_API_KEY="${PI_SHARED_API_KEY:-}"
USER_EMAIL="${USER_EMAIL:-demo.flow@example.com}"
USER_PHONE="${USER_PHONE:-0908888888}"
USER_PASSWORD="${USER_PASSWORD:-StrongPass123}"
TOPUP_AMOUNT="${TOPUP_AMOUNT:-100000.00}"

if ! command -v jq >/dev/null 2>&1; then
  echo "jq is required to run this demo script."
  exit 1
fi

if [[ -z "${DEVICE_KEY}" && -z "${PI_SHARED_API_KEY}" ]]; then
  echo "Set DEVICE_KEY for cabinet-bound auth or PI_SHARED_API_KEY for shared demo auth."
  exit 1
fi

if [[ -n "${DEVICE_KEY}" ]]; then
  DEVICE_HEADERS=(-H "X-Device-Code: ${DEVICE_CODE}" -H "X-Device-Key: ${DEVICE_KEY}")
else
  DEVICE_HEADERS=(-H "X-Device-Key: ${PI_SHARED_API_KEY}")
fi

json_post() {
  local url="$1"
  local body="$2"
  shift 2
  curl -sS -X POST "${url}" \
    -H "Content-Type: application/json" \
    "$@" \
    -d "${body}"
}

echo "1. Create demo user"
USER_RESPONSE="$(json_post "${BASE_URL}/api/v1/users" "{
  \"email\": \"${USER_EMAIL}\",
  \"full_name\": \"Demo Flow User\",
  \"phone_number\": \"${USER_PHONE}\",
  \"password\": \"${USER_PASSWORD}\"
}")"
USER_ID="$(echo "${USER_RESPONSE}" | jq -r '.id')"
echo "${USER_RESPONSE}" | jq

echo
echo "2. Create wallet"
WALLET_RESPONSE="$(json_post "${BASE_URL}/api/v1/wallets/users/${USER_ID}" '{
  "currency": "VND"
}')"
echo "${WALLET_RESPONSE}" | jq

echo
echo "3. Top up wallet"
TOPUP_RESPONSE="$(json_post "${BASE_URL}/api/v1/wallets/users/${USER_ID}/topup" "{
  \"amount\": \"${TOPUP_AMOUNT}\",
  \"description\": \"Demo flow top-up\"
}")"
echo "${TOPUP_RESPONSE}" | jq

echo
echo "4. Generate QR token"
QR_RESPONSE="$(json_post "${BASE_URL}/api/v1/qr-access/generate" "{
  \"user_id\": \"${USER_ID}\",
  \"cabinet_code\": \"${CABINET_CODE}\"
}")"
QR_TOKEN="$(echo "${QR_RESPONSE}" | jq -r '.token')"
echo "${QR_RESPONSE}" | jq

echo
echo "5. Create shopping session from QR"
SESSION_RESPONSE="$(json_post "${BASE_URL}/api/v1/sessions/from-qr" "{
  \"token\": \"${QR_TOKEN}\",
  \"cabinet_code\": \"${CABINET_CODE}\"
}" "${DEVICE_HEADERS[@]}")"
SESSION_ID="$(echo "${SESSION_RESPONSE}" | jq -r '.id')"
CABINET_ID="$(echo "${SESSION_RESPONSE}" | jq -r '.cabinet_id')"
echo "${SESSION_RESPONSE}" | jq

echo
echo "6. Send device events"
for EVENT_TYPE in unlock_sent door_opened door_closed cart_ready; do
  EVENT_RESPONSE="$(json_post "${BASE_URL}/api/v1/device-events" "{
    \"cabinet_id\": \"${CABINET_ID}\",
    \"session_id\": \"${SESSION_ID}\",
    \"device_type\": \"raspberry_pi\",
    \"device_code\": \"${DEVICE_CODE}\",
    \"event_type\": \"${EVENT_TYPE}\",
    \"correlation_id\": \"demo-${SESSION_ID}-${EVENT_TYPE}\",
    \"payload_json\": {\"event_type\": \"${EVENT_TYPE}\"}
  }" "${DEVICE_HEADERS[@]}")"
  echo "${EVENT_RESPONSE}" | jq
done

echo
echo "7. Finalize cart"
FINALIZE_RESPONSE="$(json_post "${BASE_URL}/api/v1/sessions/${SESSION_ID}/finalize-cart" '{
  "source": "pi_camera",
  "confidence": 0.97,
  "items": [
    {
      "sku": "SKU-100",
      "name": "Orange Juice",
      "unit_price": "25000.00",
      "quantity": 2
    }
  ]
}' "${DEVICE_HEADERS[@]}" -H "Idempotency-Key: demo-finalize-${SESSION_ID}")"
ORDER_ID="$(echo "${FINALIZE_RESPONSE}" | jq -r '.order.id')"
echo "${FINALIZE_RESPONSE}" | jq

echo
echo "8. Pay order"
PAYMENT_RESPONSE="$(json_post "${BASE_URL}/api/v1/payments/orders/${ORDER_ID}/pay" '{
  "description": "Demo flow payment"
}' -H "Idempotency-Key: demo-payment-${ORDER_ID}")"
echo "${PAYMENT_RESPONSE}" | jq

echo
echo "9. Fetch final session state"
curl -sS "${BASE_URL}/api/v1/sessions/${SESSION_ID}" | jq

echo
echo "Demo flow completed."
