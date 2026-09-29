#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PI_DIR="${ROOT_DIR}/edge/pi_gateway"

VENV_DIR=""
for candidate in "${PI_DIR}/.venv" "${ROOT_DIR}/.venv" "${ROOT_DIR}/.venv313"; do
  if [[ -x "${candidate}/bin/python" ]]; then
    VENV_DIR="${candidate}"
    break
  fi
done
if [[ -z "${VENV_DIR}" ]]; then
  echo "Python virtualenv not found. Create ${PI_DIR}/.venv first."
  exit 1
fi

if [[ ! -f "${PI_DIR}/.env" ]]; then
  echo "Missing ${PI_DIR}/.env. Copy edge/pi_gateway/.env.example to edge/pi_gateway/.env and update it first."
  exit 1
fi

cd "${PI_DIR}"
source "${VENV_DIR}/bin/activate"

echo "Starting Raspberry Pi gateway"
exec python -m gateway
