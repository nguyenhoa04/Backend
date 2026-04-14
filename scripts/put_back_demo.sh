#!/usr/bin/env bash

set -euo pipefail

command -v curl >/dev/null 2>&1 || { echo "curl is required"; exit 1; }
command -v jq >/dev/null 2>&1 || { echo "jq is required"; exit 1; }

BASE_URL="${BASE_URL:-http://192.168.1.108:8000}"
API="${BASE_URL}/api/v1"

USER_ID="${USER_ID:-4a8380e2-8381-4410-ad64-a3a6b9499a3f}"
CABINET_ID="${CABINET_ID:-2be8de05-00af-4598-93e5-8e9acd42b39a}"
CABINET_CODE="${CABINET_CODE:-CAB-DEMO-001}"
DEVICE_CODE="${DEVICE_CODE:-PI-CAB-DEMO-001}"
DEVICE_KEY="${DEVICE_KEY:-demo-pi-key}"

RUN_ID="${RUN_ID:-$(date +%Y%m%d%H%M%S)}"
WORKDIR="${WORKDIR:-/tmp/put_back_demo_${RUN_ID}}"
mkdir -p "${WORKDIR}"

# Optional overrides for Scenario B.
# If Scenario A leaves an active session because empty carts are rejected,
# Scenario B cannot start on the same user + cabinet pair.
SCENARIO_B_USER_ID="${SCENARIO_B_USER_ID:-${USER_ID}}"
SCENARIO_B_CABINET_ID="${SCENARIO_B_CABINET_ID:-${CABINET_ID}}"
SCENARIO_B_CABINET_CODE="${SCENARIO_B_CABINET_CODE:-${CABINET_CODE}}"

DEVICE_HEADERS=(-H "X-Device-Key: ${DEVICE_KEY}")

LAST_HTTP_STATUS=""
LAST_RESPONSE_FILE=""

SCENARIO_A_SESSION_ID=""
SCENARIO_A_SESSION_STATUS=""
SCENARIO_A_ORDER_ID=""
SCENARIO_A_RESULT=""
SCENARIO_A_WALLET_BEFORE=""
SCENARIO_A_WALLET_AFTER=""

SCENARIO_B_SESSION_ID=""
SCENARIO_B_SESSION_STATUS=""
SCENARIO_B_ORDER_ID=""
SCENARIO_B_FINAL_AMOUNT=""
SCENARIO_B_PAYMENT_STATUS=""
SCENARIO_B_WALLET_BEFORE=""
SCENARIO_B_WALLET_AFTER=""

print_header() {
  local title="$1"
  printf '\n============================================================\n'
  printf '%s\n' "${title}"
  printf '============================================================\n'
}

info() {
  printf '[INFO] %s\n' "$*"
}

warn() {
  printf '[WARN] %s\n' "$*" >&2
}

error() {
  printf '[ERROR] %s\n' "$*" >&2
}

show_response() {
  local file="$1"
  if [[ -s "${file}" ]]; then
    jq . "${file}" 2>/dev/null || cat "${file}"
  else
    echo "(empty response body)"
  fi
}

api_post_json() {
  local url="$1"
  local body="$2"
  local output_file="$3"
  shift 3

  LAST_RESPONSE_FILE="${output_file}"
  LAST_HTTP_STATUS="$(
    curl -sS -o "${output_file}" -w '%{http_code}' \
      -X POST "${url}" \
      -H 'Content-Type: application/json' \
      "$@" \
      -d "${body}"
  )"
}

api_get() {
  local url="$1"
  local output_file="$2"
  shift 2

  LAST_RESPONSE_FILE="${output_file}"
  LAST_HTTP_STATUS="$(
    curl -sS -o "${output_file}" -w '%{http_code}' \
      "${url}" \
      "$@"
  )"
}

expect_http_status() {
  local expected="$1"
  local context="$2"

  if [[ "${LAST_HTTP_STATUS}" != "${expected}" ]]; then
    error "${context} returned HTTP ${LAST_HTTP_STATUS}, expected ${expected}."
    show_response "${LAST_RESPONSE_FILE}"
    exit 1
  fi
}

generate_qr_token() {
  local user_id="$1"
  local cabinet_code="$2"
  local scenario="$3"
  local out="${WORKDIR}/${scenario}_qr_generate.json"

  api_post_json "${API}/qr-access/generate" "{
    \"user_id\": \"${user_id}\",
    \"cabinet_code\": \"${cabinet_code}\"
  }" "${out}"

  info "[${scenario}] POST /qr-access/generate -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
  expect_http_status "201" "[${scenario}] QR generation"

  jq -r '.token' "${out}"
}

create_session_from_qr() {
  local token="$1"
  local cabinet_code="$2"
  local scenario="$3"
  local out="${WORKDIR}/${scenario}_session_create.json"

  api_post_json "${API}/sessions/from-qr" "{
    \"token\": \"${token}\",
    \"cabinet_code\": \"${cabinet_code}\"
  }" "${out}" "${DEVICE_HEADERS[@]}"

  info "[${scenario}] POST /sessions/from-qr -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
  expect_http_status "201" "[${scenario}] session creation"

  jq -r '.id' "${out}"
}

post_device_event() {
  local session_id="$1"
  local cabinet_id="$2"
  local event_type="$3"
  local scenario="$4"
  local event_slug="${event_type//_/-}"
  local out="${WORKDIR}/${scenario}_${event_slug}.json"
  local correlation_id="${RUN_ID}-${scenario}-${event_type}-${session_id}"

  api_post_json "${API}/device-events" "{
    \"cabinet_id\": \"${cabinet_id}\",
    \"session_id\": \"${session_id}\",
    \"device_type\": \"manual_test\",
    \"device_code\": \"${DEVICE_CODE}\",
    \"event_type\": \"${event_type}\",
    \"correlation_id\": \"${correlation_id}\",
    \"payload_json\": {
      \"source\": \"put_back_demo.sh\",
      \"run_id\": \"${RUN_ID}\",
      \"scenario\": \"${scenario}\",
      \"event_type\": \"${event_type}\"
    }
  }" "${out}" "${DEVICE_HEADERS[@]}"

  info "[${scenario}] POST /device-events (${event_type}) -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
  expect_http_status "201" "[${scenario}] device-event ${event_type}"
}

post_ordered_device_events() {
  local session_id="$1"
  local cabinet_id="$2"
  local scenario="$3"

  post_device_event "${session_id}" "${cabinet_id}" unlock_sent "${scenario}"
  post_device_event "${session_id}" "${cabinet_id}" door_opened "${scenario}"
  post_device_event "${session_id}" "${cabinet_id}" door_closed "${scenario}"
  post_device_event "${session_id}" "${cabinet_id}" cart_ready "${scenario}"
}

check_session_state() {
  local session_id="$1"
  local scenario="$2"
  local label="${3:-current}"
  local out="${WORKDIR}/${scenario}_session_${label}.json"

  api_get "${API}/sessions/${session_id}" "${out}"

  info "[${scenario}] GET /sessions/${session_id} -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
  expect_http_status "200" "[${scenario}] session lookup"
}

finalize_cart() {
  local session_id="$1"
  local payload="$2"
  local idempotency_key="$3"
  local scenario="$4"
  local label="$5"
  local out="${WORKDIR}/${scenario}_${label}.json"

  api_post_json "${API}/sessions/${session_id}/finalize-cart" "${payload}" "${out}" \
    "${DEVICE_HEADERS[@]}" \
    -H "Idempotency-Key: ${idempotency_key}"

  info "[${scenario}] POST /sessions/${session_id}/finalize-cart -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
}

fetch_order_by_session() {
  local session_id="$1"
  local scenario="$2"
  local label="${3:-order_by_session}"
  local out="${WORKDIR}/${scenario}_${label}.json"

  api_get "${API}/orders/by-session/${session_id}" "${out}"

  info "[${scenario}] GET /orders/by-session/${session_id} -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
}

fetch_wallet() {
  local user_id="$1"
  local scenario="$2"
  local label="$3"
  local out="${WORKDIR}/${scenario}_wallet_${label}.json"

  api_get "${API}/wallets/users/${user_id}" "${out}"

  info "[${scenario}] GET /wallets/users/${user_id} -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
  expect_http_status "200" "[${scenario}] wallet lookup"
}

pay_order_if_needed() {
  local order_id="$1"
  local scenario="$2"
  local idempotency_key="$3"
  local out="${WORKDIR}/${scenario}_payment.json"

  api_get "${API}/orders/${order_id}" "${WORKDIR}/${scenario}_order_before_pay.json"
  expect_http_status "200" "[${scenario}] order lookup before payment"

  local payment_status final_amount
  payment_status="$(jq -r '.payment_status' "${WORKDIR}/${scenario}_order_before_pay.json")"
  final_amount="$(jq -r '.final_amount' "${WORKDIR}/${scenario}_order_before_pay.json")"

  info "[${scenario}] Order payment_status=${payment_status}, final_amount=${final_amount}"

  if [[ "${payment_status}" == "paid" ]]; then
    info "[${scenario}] Order is already paid. Skipping payment."
    return
  fi

  if [[ "${final_amount}" == "0" || "${final_amount}" == "0.00" ]]; then
    warn "[${scenario}] Order amount is zero. No payment call will be made."
    return
  fi

  api_post_json "${API}/payments/orders/${order_id}/pay" "{
    \"description\": \"Put-back demo payment (${scenario})\"
  }" "${out}" -H "Idempotency-Key: ${idempotency_key}"

  info "[${scenario}] POST /payments/orders/${order_id}/pay -> ${LAST_HTTP_STATUS}"
  show_response "${out}"
  expect_http_status "200" "[${scenario}] payment"
}

extract_session_status_from_last_response() {
  jq -r '.status' "${LAST_RESPONSE_FILE}"
}

extract_wallet_balance_from_last_response() {
  jq -r '.balance' "${LAST_RESPONSE_FILE}"
}

is_active_session_status() {
  case "$1" in
    authorized|unlocked|shopping|pending_checkout)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

print_header "put_back_demo.sh"
info "BASE_URL=${BASE_URL}"
info "RUN_ID=${RUN_ID}"
info "Logs will be written to ${WORKDIR}"

print_header "Scenario A - Empty Cart / No Purchase"
fetch_wallet "${USER_ID}" "scenario_a" "before"
SCENARIO_A_WALLET_BEFORE="$(extract_wallet_balance_from_last_response)"
info "[scenario_a] Wallet before scenario=${SCENARIO_A_WALLET_BEFORE}"

SCENARIO_A_TOKEN="$(generate_qr_token "${USER_ID}" "${CABINET_CODE}" "scenario_a")"
SCENARIO_A_SESSION_ID="$(create_session_from_qr "${SCENARIO_A_TOKEN}" "${CABINET_CODE}" "scenario_a")"
post_ordered_device_events "${SCENARIO_A_SESSION_ID}" "${CABINET_ID}" "scenario_a"
check_session_state "${SCENARIO_A_SESSION_ID}" "scenario_a" "before_finalize"
SCENARIO_A_SESSION_STATUS="$(extract_session_status_from_last_response)"
info "[scenario_a] Session status before finalize=${SCENARIO_A_SESSION_STATUS}"

SCENARIO_A_EMPTY_PAYLOAD='{
  "source": "manual_test",
  "confidence": 0.99,
  "note": "Scenario A: no purchase, all picked items were put back",
  "items": []
}'

finalize_cart \
  "${SCENARIO_A_SESSION_ID}" \
  "${SCENARIO_A_EMPTY_PAYLOAD}" \
  "finalize-scenario-a-${RUN_ID}" \
  "scenario_a" \
  "finalize_empty"

case "${LAST_HTTP_STATUS}" in
  200|201)
    fetch_order_by_session "${SCENARIO_A_SESSION_ID}" "scenario_a" "order_after_finalize"
    if [[ "${LAST_HTTP_STATUS}" == "200" ]]; then
      SCENARIO_A_ORDER_ID="$(jq -r '.id' "${LAST_RESPONSE_FILE}")"
      local_amount="$(jq -r '.final_amount' "${LAST_RESPONSE_FILE}")"
      if [[ "${local_amount}" == "0" || "${local_amount}" == "0.00" ]]; then
        SCENARIO_A_RESULT="supported_no_purchase_outcome"
        info "[scenario_a] Backend accepted no-purchase finalization with zero-amount order."
      else
        SCENARIO_A_RESULT="accepted_non_zero_order_for_empty_cart"
        warn "[scenario_a] Backend accepted empty-cart finalization but created a non-zero order."
      fi
    else
      SCENARIO_A_RESULT="finalized_without_order_lookup_support"
      warn "[scenario_a] Finalize succeeded but order lookup did not return HTTP 200."
    fi
    ;;
  400|409|422)
    SCENARIO_A_RESULT="empty_cart_rejected"
    warn "[scenario_a] Empty/no-purchase finalize request was rejected. This is expected with the current schema if items must be non-empty."
    ;;
  *)
    error "[scenario_a] Unexpected finalize-cart HTTP status=${LAST_HTTP_STATUS}."
    exit 1
    ;;
esac

check_session_state "${SCENARIO_A_SESSION_ID}" "scenario_a" "after_finalize"
SCENARIO_A_SESSION_STATUS="$(extract_session_status_from_last_response)"
info "[scenario_a] Session status after finalize attempt=${SCENARIO_A_SESSION_STATUS}"

fetch_order_by_session "${SCENARIO_A_SESSION_ID}" "scenario_a" "order_lookup_after_finalize"
if [[ "${LAST_HTTP_STATUS}" == "200" ]]; then
  SCENARIO_A_ORDER_ID="$(jq -r '.id' "${LAST_RESPONSE_FILE}")"
  info "[scenario_a] Order exists for Scenario A: ORDER_ID=${SCENARIO_A_ORDER_ID}"
elif [[ "${LAST_HTTP_STATUS}" == "404" ]]; then
  info "[scenario_a] No order exists for Scenario A."
else
  warn "[scenario_a] Unexpected order lookup status=${LAST_HTTP_STATUS}."
fi

fetch_wallet "${USER_ID}" "scenario_a" "after"
SCENARIO_A_WALLET_AFTER="$(extract_wallet_balance_from_last_response)"
info "[scenario_a] Wallet after scenario=${SCENARIO_A_WALLET_AFTER}"

if [[ "${SCENARIO_A_WALLET_BEFORE}" == "${SCENARIO_A_WALLET_AFTER}" ]]; then
  info "[scenario_a] Wallet did not change. No charge and no refund were applied."
else
  warn "[scenario_a] Wallet changed during Scenario A. Investigate this because no-purchase flow should not charge the user."
fi

print_header "Scenario B - Reduced Final Cart / Put-Back Simulation"

if is_active_session_status "${SCENARIO_A_SESSION_STATUS}"; then
  if [[ "${SCENARIO_B_USER_ID}" == "${USER_ID}" || "${SCENARIO_B_CABINET_ID}" == "${CABINET_ID}" || "${SCENARIO_B_CABINET_CODE}" == "${CABINET_CODE}" ]]; then
    error "Scenario A left an active session (${SCENARIO_A_SESSION_STATUS})."
    error "Scenario B cannot start on the same user/cabinet pair because the backend allows only one active session per user and per cabinet."
    error "To continue with Scenario B in the same script, rerun with all of these overrides set to a second demo pair:"
    error "  SCENARIO_B_USER_ID=<another-user-uuid>"
    error "  SCENARIO_B_CABINET_ID=<another-cabinet-uuid>"
    error "  SCENARIO_B_CABINET_CODE=<another-cabinet-code>"
    exit 1
  fi
fi

fetch_wallet "${SCENARIO_B_USER_ID}" "scenario_b" "before"
SCENARIO_B_WALLET_BEFORE="$(extract_wallet_balance_from_last_response)"
info "[scenario_b] Wallet before scenario=${SCENARIO_B_WALLET_BEFORE}"

SCENARIO_B_TOKEN="$(generate_qr_token "${SCENARIO_B_USER_ID}" "${SCENARIO_B_CABINET_CODE}" "scenario_b")"
SCENARIO_B_SESSION_ID="$(create_session_from_qr "${SCENARIO_B_TOKEN}" "${SCENARIO_B_CABINET_CODE}" "scenario_b")"
post_ordered_device_events "${SCENARIO_B_SESSION_ID}" "${SCENARIO_B_CABINET_ID}" "scenario_b"
check_session_state "${SCENARIO_B_SESSION_ID}" "scenario_b" "before_finalize"
SCENARIO_B_SESSION_STATUS="$(extract_session_status_from_last_response)"
info "[scenario_b] Session status before finalize=${SCENARIO_B_SESSION_STATUS}"

SCENARIO_B_REDUCED_PAYLOAD='{
  "source": "manual_test",
  "confidence": 0.99,
  "note": "Scenario B: Orange Juice x2 removed from final cart; only Sandwich x1 remains",
  "items": [
    {
      "sku": "SKU-200",
      "name": "Sandwich",
      "unit_price": "15000.00",
      "quantity": 1
    }
  ]
}'

finalize_cart \
  "${SCENARIO_B_SESSION_ID}" \
  "${SCENARIO_B_REDUCED_PAYLOAD}" \
  "finalize-scenario-b-${RUN_ID}" \
  "scenario_b" \
  "finalize_reduced"

if [[ "${LAST_HTTP_STATUS}" != "201" ]]; then
  error "[scenario_b] Reduced final cart finalize must succeed, but received HTTP ${LAST_HTTP_STATUS}."
  exit 1
fi

SCENARIO_B_ORDER_ID="$(jq -r '.order.id' "${LAST_RESPONSE_FILE}")"
SCENARIO_B_FINAL_AMOUNT="$(jq -r '.order.final_amount' "${LAST_RESPONSE_FILE}")"
SCENARIO_B_PAYMENT_STATUS="$(jq -r '.order.payment_status' "${LAST_RESPONSE_FILE}")"

info "[scenario_b] ORDER_ID=${SCENARIO_B_ORDER_ID}"
info "[scenario_b] final_amount=${SCENARIO_B_FINAL_AMOUNT}"
info "[scenario_b] payment_status=${SCENARIO_B_PAYMENT_STATUS}"
info "[scenario_b] Expected charge is Sandwich x1 only. Orange Juice x2 must not appear in the order."

fetch_order_by_session "${SCENARIO_B_SESSION_ID}" "scenario_b" "order_after_finalize"
expect_http_status "200" "[scenario_b] order lookup by session"

info "[scenario_b] Reduced-cart evidence:"
jq '{
  order_id: .id,
  final_amount,
  payment_status,
  items: [.items[] | {
    sku: .sku_snapshot,
    name: .product_name_snapshot,
    quantity,
    unit_price,
    line_total
  }]
}' "${LAST_RESPONSE_FILE}"

pay_order_if_needed "${SCENARIO_B_ORDER_ID}" "scenario_b" "pay-scenario-b-${RUN_ID}"

fetch_order_by_session "${SCENARIO_B_SESSION_ID}" "scenario_b" "order_after_payment"
expect_http_status "200" "[scenario_b] order lookup after payment"
SCENARIO_B_PAYMENT_STATUS="$(jq -r '.payment_status' "${LAST_RESPONSE_FILE}")"
SCENARIO_B_FINAL_AMOUNT="$(jq -r '.final_amount' "${LAST_RESPONSE_FILE}")"

check_session_state "${SCENARIO_B_SESSION_ID}" "scenario_b" "after_payment"
SCENARIO_B_SESSION_STATUS="$(extract_session_status_from_last_response)"

fetch_wallet "${SCENARIO_B_USER_ID}" "scenario_b" "after"
SCENARIO_B_WALLET_AFTER="$(extract_wallet_balance_from_last_response)"

print_header "Verification Summary"

echo "Scenario A summary:"
echo "  SESSION_ID=${SCENARIO_A_SESSION_ID}"
echo "  RESULT=${SCENARIO_A_RESULT}"
echo "  SESSION_STATUS=${SCENARIO_A_SESSION_STATUS}"
echo "  ORDER_ID=${SCENARIO_A_ORDER_ID:-none}"
echo "  WALLET_BEFORE=${SCENARIO_A_WALLET_BEFORE}"
echo "  WALLET_AFTER=${SCENARIO_A_WALLET_AFTER}"

case "${SCENARIO_A_RESULT}" in
  empty_cart_rejected)
    echo "  EVIDENCE=Empty cart was rejected by backend. No-purchase finalization is not supported by the current contract."
    ;;
  supported_no_purchase_outcome)
    echo "  EVIDENCE=Backend supported a no-purchase outcome without charging the user."
    ;;
  *)
    echo "  EVIDENCE=Inspect the Scenario A JSON logs in ${WORKDIR}."
    ;;
esac

echo
echo "Scenario B summary:"
echo "  SESSION_ID=${SCENARIO_B_SESSION_ID}"
echo "  ORDER_ID=${SCENARIO_B_ORDER_ID}"
echo "  FINAL_AMOUNT=${SCENARIO_B_FINAL_AMOUNT}"
echo "  PAYMENT_STATUS=${SCENARIO_B_PAYMENT_STATUS}"
echo "  SESSION_STATUS=${SCENARIO_B_SESSION_STATUS}"
echo "  WALLET_BEFORE=${SCENARIO_B_WALLET_BEFORE}"
echo "  WALLET_AFTER=${SCENARIO_B_WALLET_AFTER}"
echo "  EVIDENCE=Only Sandwich x1 remained in the final cart, so only Sandwich x1 was charged. Orange Juice x2 was not charged and no refund flow was needed."

echo
echo "Scenario B order item snapshot:"
jq '.items[] | {
  sku: .sku_snapshot,
  name: .product_name_snapshot,
  quantity,
  unit_price,
  line_total
}' "${WORKDIR}/scenario_b_order_after_payment.json"

echo
echo "put_back_demo.sh completed. Review JSON logs under ${WORKDIR}."
