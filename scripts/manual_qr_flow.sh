#!/usr/bin/env bash
set -euo pipefail

command -v curl >/dev/null 2>&1 || { echo "curl is required"; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "python3 is required"; exit 1; }

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
API="${BASE_URL%/}/api/v1"

CABINET_CODE="${CABINET_CODE:-CAB-DEMO-001}"
DEVICE_CODE="${DEVICE_CODE:-PI-CAB-DEMO-001}"
DEVICE_KEY="${DEVICE_KEY:-demo-key-cab-demo-001}"
USER_EMAIL="${USER_EMAIL:-demo.user@example.com}"
AUTO_DOOR_EVENTS="${AUTO_DOOR_EVENTS:-true}"
AUTO_PAY="${AUTO_PAY:-true}"
RUN_ID="${RUN_ID:-$(date +%Y%m%d%H%M%S)}"
WORKDIR="${WORKDIR:-/tmp/manual_qr_flow_${RUN_ID}}"

mkdir -p "${WORKDIR}"

LAST_HTTP_STATUS=""
LAST_RESPONSE_FILE=""

info() {
  printf '[INFO] %s\n' "$*"
}

warn() {
  printf '[WARN] %s\n' "$*" >&2
}

error() {
  printf '[ERROR] %s\n' "$*" >&2
}

show_json() {
  local file="$1"
  python3 - "$file" <<'PY'
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
if not path.exists() or path.stat().st_size == 0:
    print("(empty response body)")
    raise SystemExit(0)

try:
    data = json.loads(path.read_text())
except Exception:
    print(path.read_text())
    raise SystemExit(0)

print(json.dumps(data, indent=2, ensure_ascii=False))
PY
}

json_field() {
  local file="$1"
  local expr="$2"
  python3 - "$file" "$expr" <<'PY'
import json
import sys

file_path, expr = sys.argv[1], sys.argv[2]
data = json.load(open(file_path))
value = data
for part in expr.split('.'):
    if not part:
        continue
    value = value[part]
if isinstance(value, bool):
    print("true" if value else "false")
elif value is None:
    print("")
else:
    print(value)
PY
}

json_find_id_by_field() {
  local file="$1"
  local field="$2"
  local expected="$3"
  python3 - "$file" "$field" "$expected" <<'PY'
import json
import sys

file_path, field, expected = sys.argv[1], sys.argv[2], sys.argv[3]
data = json.load(open(file_path))
for item in data.get("items", []):
    if str(item.get(field, "")) == expected:
        print(item["id"])
        raise SystemExit(0)
raise SystemExit(1)
PY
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

expect_http_status() {
  local expected="$1"
  local context="$2"
  if [[ "${LAST_HTTP_STATUS}" != "${expected}" ]]; then
    error "${context} returned HTTP ${LAST_HTTP_STATUS}, expected ${expected}"
    show_json "${LAST_RESPONSE_FILE}"
    exit 1
  fi
}

wait_for_enter() {
  local prompt="$1"
  printf '\n%s' "${prompt}"
  read -r _
}

resolve_user_id() {
  local out="${WORKDIR}/users.json"
  api_get "${API}/users?limit=100" "${out}"
  expect_http_status "200" "List users"
  json_find_id_by_field "${out}" "email" "${USER_EMAIL}"
}

resolve_cabinet_id() {
  local out="${WORKDIR}/cabinets.json"
  api_get "${API}/cabinets?limit=100" "${out}"
  expect_http_status "200" "List cabinets"
  json_find_id_by_field "${out}" "cabinet_code" "${CABINET_CODE}"
}

generate_qr_token() {
  local user_id="$1"
  local out="${WORKDIR}/qr_token.json"
  api_post_json "${API}/qr-access/generate" "{
    \"user_id\": \"${user_id}\",
    \"cabinet_code\": \"${CABINET_CODE}\"
  }" "${out}"
  expect_http_status "201" "Generate QR token"
  json_field "${out}" "token"
}

find_active_session_id() {
  local user_id="$1"
  local out="${WORKDIR}/sessions.json"
  api_get "${API}/sessions?limit=100" "${out}"
  expect_http_status "200" "List sessions"
  python3 - "$out" "$user_id" "$CABINET_CODE" <<'PY'
import json
import sys

file_path, user_id, cabinet_code = sys.argv[1], sys.argv[2], sys.argv[3]
data = json.load(open(file_path))
for item in data.get("items", []):
    if item.get("user_id") != user_id:
        continue
    if item.get("cabinet_code") != cabinet_code:
        continue
    if item.get("status") in {"completed", "cancelled", "failed"}:
        continue
    print(item["id"])
    raise SystemExit(0)
raise SystemExit(1)
PY
}

post_device_event() {
  local cabinet_id="$1"
  local session_id="$2"
  local event_type="$3"
  local out="${WORKDIR}/event_${event_type}.json"
  api_post_json "${API}/device-events" "{
    \"cabinet_id\": \"${cabinet_id}\",
    \"session_id\": \"${session_id}\",
    \"device_type\": \"raspberry_pi\",
    \"device_code\": \"${DEVICE_CODE}\",
    \"event_type\": \"${event_type}\",
    \"correlation_id\": \"manual-${event_type}-${RUN_ID}\",
    \"payload_json\": {
      \"source\": \"manual_qr_flow.sh\",
      \"run_id\": \"${RUN_ID}\"
    }
  }" "${out}" \
    -H "X-Device-Code: ${DEVICE_CODE}" \
    -H "X-Device-Key: ${DEVICE_KEY}"
  expect_http_status "201" "Device event ${event_type}"
  info "Posted device event ${event_type}"
}

show_session() {
  local session_id="$1"
  local out="${WORKDIR}/session_current.json"
  api_get "${API}/sessions/${session_id}" "${out}"
  expect_http_status "200" "Get session"
  show_json "${out}"
}

show_session_events() {
  local session_id="$1"
  local out="${WORKDIR}/session_events.json"
  api_get "${API}/device-events/sessions/${session_id}" "${out}"
  expect_http_status "200" "Get session events"
  show_json "${out}"
}

get_order_id_by_session() {
  local session_id="$1"
  local out="${WORKDIR}/order_by_session.json"
  api_get "${API}/orders/by-session/${session_id}" "${out}"
  if [[ "${LAST_HTTP_STATUS}" == "404" ]]; then
    return 1
  fi
  expect_http_status "200" "Get order by session"
  json_field "${out}" "id"
}

pay_order() {
  local order_id="$1"
  local out="${WORKDIR}/payment.json"
  api_post_json "${API}/payments/orders/${order_id}/pay" '{
    "description": "Manual QR flow test"
  }' "${out}" \
    -H "Idempotency-Key: pay-${RUN_ID}"
  expect_http_status "200" "Pay order"
  show_json "${out}"
}

main() {
  info "BASE_URL=${BASE_URL}"
  info "CABINET_CODE=${CABINET_CODE}"
  info "DEVICE_CODE=${DEVICE_CODE}"
  info "USER_EMAIL=${USER_EMAIL}"
  info "AUTO_DOOR_EVENTS=${AUTO_DOOR_EVENTS}"
  info "AUTO_PAY=${AUTO_PAY}"

  local user_id cabinet_id token session_id order_id

  user_id="$(resolve_user_id)" || {
    error "Could not resolve demo user by email ${USER_EMAIL}. Run scripts/seed_demo.py first."
    exit 1
  }
  cabinet_id="$(resolve_cabinet_id)" || {
    error "Could not resolve cabinet ${CABINET_CODE}. Run scripts/seed_demo.py first."
    exit 1
  }

  info "Resolved USER_ID=${user_id}"
  info "Resolved CABINET_ID=${cabinet_id}"

  token="$(generate_qr_token "${user_id}")"
  info "QR token generated: ${token}"

  printf '\nNext step on Raspberry Pi terminal:\n'
  printf '  qr %s\n' "${token}"
  wait_for_enter "Press ENTER here after you have run that command on the Pi..."

  session_id="$(find_active_session_id "${user_id}")" || {
    error "No active session found after QR step."
    exit 1
  }
  info "Resolved SESSION_ID=${session_id}"

  printf '\nCurrent session state:\n'
  show_session "${session_id}"

  if [[ "${AUTO_DOOR_EVENTS}" == "true" ]]; then
    wait_for_enter "Press ENTER to post manual door_opened..."
    post_device_event "${cabinet_id}" "${session_id}" "door_opened"

    wait_for_enter "Press ENTER after placing/removing products, then manual door_closed will be posted..."
    post_device_event "${cabinet_id}" "${session_id}" "door_closed"
  else
    warn "AUTO_DOOR_EVENTS=false, expecting ESP32 to send door_opened and door_closed itself."
    wait_for_enter "Press ENTER after the cabinet has really been opened and closed..."
  fi

  printf '\nSession events so far:\n'
  show_session_events "${session_id}"

  printf '\nNext step on Raspberry Pi terminal:\n'
  printf '  finalize\n'
  wait_for_enter "Press ENTER here after you have run finalize on the Pi..."

  order_id="$(get_order_id_by_session "${session_id}")" || {
    error "No order found for session after finalize. Common causes: temp cart is empty or cart_ready/finalize failed."
    printf '\nLatest session:\n'
    show_session "${session_id}"
    printf '\nLatest session events:\n'
    show_session_events "${session_id}"
    exit 1
  }

  info "Resolved ORDER_ID=${order_id}"

  printf '\nOrder created:\n'
  show_json "${WORKDIR}/order_by_session.json"

  if [[ "${AUTO_PAY}" == "true" ]]; then
    wait_for_enter "Press ENTER to pay the order..."
    pay_order "${order_id}"
  fi

  printf '\nFinal session:\n'
  show_session "${session_id}"

  printf '\nFinal order:\n'
  api_get "${API}/orders/${order_id}" "${WORKDIR}/order_final.json"
  expect_http_status "200" "Get final order"
  show_json "${WORKDIR}/order_final.json"

  printf '\nFlow completed.\n'
}

main "$@"
