#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PI_DIR="${ROOT_DIR}/edge/pi_gateway"

if [[ -x "${ROOT_DIR}/.venv/bin/python" ]]; then
  VENV_DIR="${ROOT_DIR}/.venv"
elif [[ -x "${ROOT_DIR}/.venv313/bin/python" ]]; then
  VENV_DIR="${ROOT_DIR}/.venv313"
else
  echo "Python virtualenv not found. On Raspberry Pi OS run: /usr/bin/python3 ${ROOT_DIR}/scripts/setup_pi_gateway.py"
  exit 1
fi

if [[ ! -f "${PI_DIR}/.env" ]]; then
  echo "Missing ${PI_DIR}/.env. Copy edge/pi_gateway/.env.example to edge/pi_gateway/.env and update it first."
  exit 1
fi

cd "${PI_DIR}"
source "${VENV_DIR}/bin/activate"

echo "Starting Raspberry Pi gateway"
exec python app.py
