"""Run the local payOS sandbox.

payOS does not host a sandbox. This process implements the payment-link API at
http://127.0.0.1:8787 using the sandbox credentials in .env.
"""

import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.payos_sandbox import (  # noqa: E402
    SANDBOX_API_KEY,
    SANDBOX_CHECKSUM_KEY,
    SANDBOX_CLIENT_ID,
    create_sandbox_app,
)


ENV_BLOCK = """
PAYOS_SANDBOX=true
PAYOS_CLIENT_ID=sandbox-client
PAYOS_API_KEY=sandbox-api-key
PAYOS_CHECKSUM_KEY=sandbox-checksum-key
PAYOS_BASE_URL=http://127.0.0.1:8787
PAYOS_RETURN_URL=http://127.0.0.1:8000/payos/return
PAYOS_CANCEL_URL=http://127.0.0.1:8000/payos/cancel
""".strip() + "\n"


def ensure_sandbox_env() -> None:
    env_path = ROOT / ".env"
    existing = env_path.read_text() if env_path.exists() else ""
    missing = []
    for line in ENV_BLOCK.splitlines():
        key = line.split("=", 1)[0]
        if not any(row.startswith(f"{key}=") and row.split("=", 1)[1].strip() for row in existing.splitlines()):
            missing.append(line)
    if not missing:
        return
    prefix = "" if not existing or existing.endswith("\n") else "\n"
    env_path.write_text(existing + prefix + "\n".join(missing) + "\n")


def main() -> None:
    ensure_sandbox_env()
    app = create_sandbox_app(
        client_id=SANDBOX_CLIENT_ID,
        api_key=SANDBOX_API_KEY,
        checksum_key=SANDBOX_CHECKSUM_KEY,
    )
    print("payOS sandbox listening on http://127.0.0.1:8787")
    uvicorn.run(app, host="127.0.0.1", port=8787, log_level="info")


if __name__ == "__main__":
    main()
