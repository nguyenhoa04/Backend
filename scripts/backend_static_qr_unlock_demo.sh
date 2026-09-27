#!/usr/bin/env bash
set -euo pipefail

command -v curl >/dev/null 2>&1 || { echo "curl is required"; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "python3 is required"; exit 1; }

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
API="${BASE_URL%/}/api/v1"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_ID="${RUN_ID:-$(date +%Y%m%d%H%M%S)}"
RUN_SUFFIX="${RUN_ID: -6}"

CABINET_CODE="${CABINET_CODE:-CAB-DEMO-${RUN_SUFFIX}}"
DEVICE_CODE="${DEVICE_CODE:-PI-${CABINET_CODE}}"
DEVICE_KEY="${DEVICE_KEY:-}"
USER_EMAIL="${USER_EMAIL:-demo.unlock.${RUN_ID}@example.com}"
USER_PASSWORD="${USER_PASSWORD:-StrongPass123}"
ADMIN_EMAIL="${ADMIN_EMAIL:-admin@example.com}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-AdminPass123}"
CREATE_DEMO_CABINET="${CREATE_DEMO_CABINET:-true}"
WORKDIR="${WORKDIR:-/tmp/backend_static_qr_unlock_demo_${RUN_ID}}"

mkdir -p "${WORKDIR}"

LAST_HTTP_STATUS=""
LAST_RESPONSE_FILE=""

info() {
  printf '[INFO] %s\n' "$*"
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

data = json.load(open(sys.argv[1]))
value = data
for part in sys.argv[2].split("."):
    if part:
        value = value[part]
print("" if value is None else value)
PY
}

json_find_field_by_field() {
  local file="$1"
  local match_field="$2"
  local expected="$3"
  local output_field="$4"
  python3 - "$file" "$match_field" "$expected" "$output_field" <<'PY'
import json
import sys

file_path, match_field, expected, output_field = sys.argv[1:]
data = json.load(open(file_path))
for item in data.get("items", []):
    if str(item.get(match_field, "")) == expected:
        print(item[output_field])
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

main() {
  info "BASE_URL=${BASE_URL}"
  info "CABINET_CODE=${CABINET_CODE}"
  info "DEVICE_CODE=${DEVICE_CODE}"
  info "USER_EMAIL=${USER_EMAIL}"

  api_get "${BASE_URL%/}/health" "${WORKDIR}/health.json"
  expect_http_status "200" "Health check"

  if [[ "${CREATE_DEMO_CABINET}" == "true" ]]; then
    info "Logging in as admin for cabinet management"
    api_post_json "${API}/auth/login" "{
      \"email\": \"${ADMIN_EMAIL}\",
      \"password\": \"${ADMIN_PASSWORD}\"
    }" "${WORKDIR}/admin_login.json"
    expect_http_status "200" "Admin login"
    admin_access_token="$(json_field "${WORKDIR}/admin_login.json" "access_token")"

    info "Preparing demo cabinet"
    api_post_json "${API}/cabinets" "{
      \"cabinet_code\": \"${CABINET_CODE}\",
      \"name\": \"Backend QR Demo ${RUN_ID}\",
      \"device_code\": \"${DEVICE_CODE}\",
      \"status\": \"active\"
    }" "${WORKDIR}/create_cabinet.json" \
      -H "Authorization: Bearer ${admin_access_token}"
    if [[ "${LAST_HTTP_STATUS}" == "201" ]]; then
      cabinet_id="$(json_field "${WORKDIR}/create_cabinet.json" "id")"
    elif [[ "${LAST_HTTP_STATUS}" == "409" ]]; then
      api_get "${API}/cabinets?limit=100" "${WORKDIR}/cabinets.json" \
        -H "Authorization: Bearer ${admin_access_token}"
      expect_http_status "200" "List cabinets"
      cabinet_id="$(json_find_field_by_field "${WORKDIR}/cabinets.json" "cabinet_code" "${CABINET_CODE}" "id")"
    else
      expect_http_status "201" "Create cabinet"
    fi

    api_post_json "${API}/cabinets/${cabinet_id}/rotate-device-credentials" "{}" "${WORKDIR}/device_credentials.json" \
      -H "Authorization: Bearer ${admin_access_token}"
    expect_http_status "200" "Rotate device credentials"
    DEVICE_CODE="$(json_field "${WORKDIR}/device_credentials.json" "device_code")"
    DEVICE_KEY="$(json_field "${WORKDIR}/device_credentials.json" "device_api_key")"
    info "Prepared cabinet_id=${cabinet_id}"
  fi

  if [[ -z "${DEVICE_KEY}" ]]; then
    error "DEVICE_KEY is required when CREATE_DEMO_CABINET=false"
    exit 1
  fi

  info "1) App login"
  api_post_json "${API}/auth/login" "{
    \"email\": \"${USER_EMAIL}\",
    \"password\": \"${USER_PASSWORD}\"
  }" "${WORKDIR}/login.json"
  if [[ "${LAST_HTTP_STATUS}" == "401" ]]; then
    info "User does not exist yet; registering demo user"
    api_post_json "${API}/auth/register" "{
      \"email\": \"${USER_EMAIL}\",
      \"full_name\": \"Backend Demo User\",
      \"phone_number\": null,
      \"password\": \"${USER_PASSWORD}\"
    }" "${WORKDIR}/login.json"
    expect_http_status "201" "Register"
  else
    expect_http_status "200" "Login"
  fi
  access_token="$(json_field "${WORKDIR}/login.json" "access_token")"
  user_id="$(json_field "${WORKDIR}/login.json" "user.id")"
  info "Logged in user_id=${user_id}"

  info "2) App scans static cabinet QR and requests unlock"
  api_post_json "${API}/sessions/request-unlock" "{
    \"cabinet_code\": \"${CABINET_CODE}\"
  }" "${WORKDIR}/request_unlock.json" \
    -H "Authorization: Bearer ${access_token}"
  expect_http_status "201" "Request unlock"
  session_id="$(json_field "${WORKDIR}/request_unlock.json" "session_id")"
  info "Created authorized session_id=${session_id}"
  show_json "${WORKDIR}/request_unlock.json"

  info "3) Simulated Pi polls pending unlock"
  api_get "${API}/device/pending-unlock" "${WORKDIR}/pending_unlock.json" \
    -H "X-Device-Code: ${DEVICE_CODE}" \
    -H "X-Device-Key: ${DEVICE_KEY}"
  expect_http_status "200" "Pending unlock poll"
  pending_session_id="$(json_field "${WORKDIR}/pending_unlock.json" "session_id")"
  cabinet_id="$(json_field "${WORKDIR}/pending_unlock.json" "cabinet_id")"
  if [[ "${pending_session_id}" != "${session_id}" ]]; then
    error "Pending session mismatch: got ${pending_session_id}, expected ${session_id}"
    show_json "${WORKDIR}/pending_unlock.json"
    exit 1
  fi
  show_json "${WORKDIR}/pending_unlock.json"

  info "4) Simulated Pi reports UNLOCK sent"
  api_post_json "${API}/device-events" "{
    \"cabinet_id\": \"${cabinet_id}\",
    \"session_id\": \"${session_id}\",
    \"device_type\": \"raspberry_pi\",
    \"device_code\": \"${DEVICE_CODE}\",
    \"event_type\": \"unlock_sent\",
    \"correlation_id\": \"backend-demo-unlock-${RUN_ID}\",
    \"payload_json\": {
      \"source\": \"backend_static_qr_unlock_demo.sh\",
      \"uart_command\": \"UNLOCK\\\\n\"
    }
  }" "${WORKDIR}/unlock_sent.json" \
    -H "X-Device-Code: ${DEVICE_CODE}" \
    -H "X-Device-Key: ${DEVICE_KEY}" \
    -H "Idempotency-Key: unlock-sent-${RUN_ID}"
  expect_http_status "201" "Device event unlock_sent"
  show_json "${WORKDIR}/unlock_sent.json"

  info "5) Verify session is unlocked"
  api_get "${API}/sessions/${session_id}" "${WORKDIR}/session_after_unlock.json"
  expect_http_status "200" "Get session after unlock"
  status="$(json_field "${WORKDIR}/session_after_unlock.json" "status")"
  show_json "${WORKDIR}/session_after_unlock.json"
  if [[ "${status}" != "unlocked" ]]; then
    error "Expected final session status unlocked, got ${status}"
    exit 1
  fi

  info "Demo passed. Workdir: ${WORKDIR}"
}

main "$@"
