PYTHON=.venv313/bin/python
PIP=.venv313/bin/pip

.PHONY: install install-edge run test test-backend test-edge test-mobile compile seed migrate migrate-down migrate-revision migrate-autogenerate demo pi-demo payos-sandbox

payos-sandbox:
	$(PYTHON) scripts/payos_sandbox.py

install:
	$(PIP) install -r backend/requirements.txt

install-edge:
	$(PIP) install -r edge/pi_gateway/requirements.txt

run:
	cd backend && ../$(PYTHON) -m uvicorn main:app --reload --host 0.0.0.0 --port 8000

test:
	$(PYTHON) -m pytest -q

test-backend:
	cd backend && ../$(PYTHON) -m pytest -q tests

test-edge:
	cd edge/pi_gateway && ../../$(PYTHON) -m pytest -q tests

test-mobile:
	cd mobile && flutter test

compile:
	python3 -m compileall backend edge/pi_gateway edge/raspberry_pi_legacy scripts

seed:
	cd backend && ../$(PYTHON) ../scripts/seed_demo.py

demo:
	bash scripts/demo_flow.sh

pi-demo:
	bash scripts/pi_demo_flow.sh

migrate:
	cd backend && ../$(PYTHON) -m alembic upgrade head

migrate-down:
	cd backend && ../$(PYTHON) -m alembic downgrade -1

migrate-revision:
	cd backend && ../$(PYTHON) -m alembic revision -m "$(m)"

migrate-autogenerate:
	cd backend && ../$(PYTHON) -m alembic revision --autogenerate -m "$(m)"
