# Documentation

The backend is the source of truth for the Smart Grab-and-Go Vending Cabinet. The phone starts a visit, the Raspberry Pi reports what the cabinet did, and this API decides the order and the payment.

| Document | What it answers |
| --- | --- |
| [Architecture](architecture.md) | How the phone, Pi, ESP32, database, and payOS fit together, and how the code is layered |
| [Workflows](workflows.md) | Shopping, session state, wallet payment, payOS, registration, and cabinet refill |
| [API reference](api.md) | Every HTTP route, who may call it, and the error envelope |
| [Demo flow](demo-flow.md) | Scripted walkthrough for a supervisor demo |
| [Raspberry Pi contract](raspberry-pi-integration.md) | What the Pi may send, and what it must not decide |
| [Distributed run](distributed-run.md) | Running the API on a laptop and the gateway on a Pi |

Interactive OpenAPI is served at `/docs` when the API is running.
