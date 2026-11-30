PYTHON=.venv313/bin/python
UVICORN=.venv313/bin/uvicorn
ALEMBIC=.venv313/bin/alembic

.PHONY: install run test compile seed migrate migrate-down migrate-revision demo pi-demo payos-sandbox

install:
	uv venv .venv313 --python 3.13 --allow-existing
	uv pip install -r requirements.txt --python .venv313/bin/python

payos-sandbox:
	$(PYTHON) scripts/payos_sandbox.py

run:
	$(UVICORN) main:app --reload --host 0.0.0.0 --port 8000

test:
	$(PYTHON) -m pytest -q

compile:
	python3 -m compileall main.py app scripts tests migrations

seed:
	$(PYTHON) scripts/seed_demo.py

demo:
	bash scripts/demo_flow.sh

pi-demo:
	bash scripts/pi_demo_flow.sh

migrate:
	$(ALEMBIC) upgrade head

migrate-down:
	$(ALEMBIC) downgrade -1

migrate-revision:
	$(ALEMBIC) revision -m "$(m)"
