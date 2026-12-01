"""Run the project's local payment simulator without changing .env or a DB."""
import sys
from pathlib import Path

import uvicorn

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from app.services.payos_sandbox import create_sandbox_app


if __name__ == "__main__":
    uvicorn.run(create_sandbox_app(), host="127.0.0.1", port=8787)
