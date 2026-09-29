#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="${ROOT_DIR}/backend"

VENV_DIR=""
for candidate in "${BACKEND_DIR}/.venv" "${BACKEND_DIR}/.venv313" "${ROOT_DIR}/.venv" "${ROOT_DIR}/.venv313"; do
  if [[ -x "${candidate}/bin/python" ]]; then
    VENV_DIR="${candidate}"
    break
  fi
done
if [[ -z "${VENV_DIR}" ]]; then
  echo "Python virtualenv not found. Create ${BACKEND_DIR}/.venv first."
  exit 1
fi

if [[ ! -f "${BACKEND_DIR}/.env" ]]; then
  echo "Missing ${BACKEND_DIR}/.env. Copy backend/.env.example to backend/.env and update it first."
  exit 1
fi

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8000}"

cd "${BACKEND_DIR}"
source "${VENV_DIR}/bin/activate"

echo "Starting FastAPI backend on ${HOST}:${PORT}"
exec python -m uvicorn main:app --host "${HOST}" --port "${PORT}"
