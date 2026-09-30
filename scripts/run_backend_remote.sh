#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="${ROOT_DIR}/backend"

if [[ -x "${ROOT_DIR}/.venv/bin/python" ]]; then
  VENV_DIR="${ROOT_DIR}/.venv"
elif [[ -x "${ROOT_DIR}/.venv313/bin/python" ]]; then
  VENV_DIR="${ROOT_DIR}/.venv313"
else
  echo "Python virtualenv not found. Create ${ROOT_DIR}/.venv or ${ROOT_DIR}/.venv313 first."
  exit 1
fi

if [[ ! -f "${ROOT_DIR}/.env" ]]; then
  echo "Missing ${ROOT_DIR}/.env. Copy .env.example to .env and update it first."
  exit 1
fi

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8000}"

cd "${BACKEND_DIR}"
source "${VENV_DIR}/bin/activate"

echo "Starting FastAPI backend on ${HOST}:${PORT}"
exec python -m uvicorn main:app --host "${HOST}" --port "${PORT}"
