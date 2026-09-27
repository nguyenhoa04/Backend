#!/usr/bin/env bash

set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
CABINET_CODE="${CABINET_CODE:-CAB-DEMO-001}"
DEVICE_CODE="${DEVICE_CODE:-PI-CAB-DEMO-001}"
DEVICE_KEY="${DEVICE_KEY:-}"
USER_EMAIL="${USER_EMAIL:-demo.flow@example.com}"
USER_PASSWORD="${USER_PASSWORD:-StrongPass123}"
TOPUP_AMOUNT="${TOPUP_AMOUNT:-100000.00}"

if ! command -v jq >/dev/null 2>&1; then
  echo "jq is required to run this demo script."
  exit 1
fi

if [[ -z "${DEVICE_KEY}" ]]; then
  echo "Set DEVICE_KEY to the cabinet-specific key returned by credential rotation."
  exit 1
fi

DEVICE_HEADERS=(-H "X-Device-Code: ${DEVICE_CODE}" -H "X-Device-Key: ${DEVICE_KEY}")

json_post() {
  local url="$1"
  local body="$2"
  shift 2
  curl -sS -X POST "${url}" \
    -H "Content-Type: application/json" \
    "$@" \
    -d "${body}"
}

echo "1. Login or register demo user"
AUTH_RESPONSE="$(json_post "${BASE_URL}/api/v1/auth/login" "{
  \"email\": \"${USER_EMAIL}\",
  \"password\": \"${USER_PASSWORD}\"
}")"
if [[ "$(echo "${AUTH_RESPONSE}" | jq -r '.access_token // empty')" == "" ]]; then
  AUTH_RESPONSE="$(json_post "${BASE_URL}/api/v1/auth/register" "{
  \"email\": \"${USER_EMAIL}\",
  \"full_name\": \"Demo Flow User\",
  \"password\": \"${USER_PASSWORD}\"
}")"
fi
USER_ID="$(echo "${AUTH_RESPONSE}" | jq -r '.user.id')"
ACCESS_TOKEN="$(echo "${AUTH_RESPONSE}" | jq -r '.access_token')"
if [[ -z "${ACCESS_TOKEN}" || "${ACCESS_TOKEN}" == "null" || -z "${USER_ID}" || "${USER_ID}" == "null" ]]; then
  echo "Authentication failed: ${AUTH_RESPONSE}" >&2
  exit 1
fi
USER_HEADERS=(-H "Authorization: Bearer ${ACCESS_TOKEN}")
echo "${AUTH_RESPONSE}" | jq

echo
echo "2. Create wallet"
WALLET_RESPONSE="$(json_post "${BASE_URL}/api/v1/wallets/users/${USER_ID}" '{
  "currency": "VND"
}' "${USER_HEADERS[@]}")"
echo "${WALLET_RESPONSE}" | jq

echo
echo "3. Top up wallet"
TOPUP_RESPONSE="$(json_post "${BASE_URL}/api/v1/wallets/users/${USER_ID}/topup" "{
  \"amount\": \"${TOPUP_AMOUNT}\",
  \"description\": \"Demo flow top-up\"
}" "${USER_HEADERS[@]}" -H "Idempotency-Key: demo-topup-${USER_ID}")"
echo "${TOPUP_RESPONSE}" | jq

echo
echo "4. Generate QR token"
QR_RESPONSE="$(json_post "${BASE_URL}/api/v1/qr-access/generate" "{
  \"user_id\": \"${USER_ID}\",
  \"cabinet_code\": \"${CABINET_CODE}\"
}" "${USER_HEADERS[@]}" -H "Idempotency-Key: demo-qr-${USER_ID}-${CABINET_CODE}")"
QR_TOKEN="$(echo "${QR_RESPONSE}" | jq -r '.token')"
if [[ -z "${QR_TOKEN}" || "${QR_TOKEN}" == "null" ]]; then
  echo "QR generation failed: ${QR_RESPONSE}" >&2
  exit 1
fi
echo "${QR_RESPONSE}" | jq

echo
echo "5. Create shopping session from QR"
SESSION_RESPONSE="$(json_post "${BASE_URL}/api/v1/sessions/from-qr" "{
  \"token\": \"${QR_TOKEN}\",
  \"cabinet_code\": \"${CABINET_CODE}\"
}" "${DEVICE_HEADERS[@]}" -H "Idempotency-Key: demo-session-${QR_TOKEN}")"
SESSION_ID="$(echo "${SESSION_RESPONSE}" | jq -r '.id')"
CABINET_ID="$(echo "${SESSION_RESPONSE}" | jq -r '.cabinet_id')"
if [[ -z "${SESSION_ID}" || "${SESSION_ID}" == "null" ]]; then
  echo "Session creation failed: ${SESSION_RESPONSE}" >&2
  exit 1
fi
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
  }" "${DEVICE_HEADERS[@]}" -H "Idempotency-Key: demo-event-${SESSION_ID}-${EVENT_TYPE}")"
  echo "${EVENT_RESPONSE}" | jq
done

echo
echo "7. Finalize cart"
FINALIZE_RESPONSE="$(json_post "${BASE_URL}/api/v1/sessions/${SESSION_ID}/finalize-cart" '{
  "source": "pi_camera",
  "confidence": 0.97,
  "items": [
    {
      "sku": "milo",
      "name": "Milo",
      "unit_price": "12000.00",
      "quantity": 2
    }
  ]
}' "${DEVICE_HEADERS[@]}" -H "Idempotency-Key: demo-finalize-${SESSION_ID}")"
ORDER_ID="$(echo "${FINALIZE_RESPONSE}" | jq -r '.order.id')"
if [[ -z "${ORDER_ID}" || "${ORDER_ID}" == "null" ]]; then
  echo "Cart finalization failed: ${FINALIZE_RESPONSE}" >&2
  exit 1
fi
echo "${FINALIZE_RESPONSE}" | jq

echo
echo "8. Pay order"
PAYMENT_RESPONSE="$(json_post "${BASE_URL}/api/v1/payments/orders/${ORDER_ID}/pay" '{
  "description": "Demo flow payment"
}' "${USER_HEADERS[@]}" -H "Idempotency-Key: demo-payment-${ORDER_ID}")"
echo "${PAYMENT_RESPONSE}" | jq

echo
echo "9. Fetch final session state"
curl -sS "${BASE_URL}/api/v1/sessions/${SESSION_ID}" "${USER_HEADERS[@]}" | jq

echo
echo "Demo flow completed."
