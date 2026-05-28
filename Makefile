PYTHON=.venv313/bin/python
UVICORN=.venv313/bin/uvicorn
ALEMBIC=.venv313/bin/alembic
PIP=.venv313/bin/pip

.PHONY: install run test compile seed migrate migrate-down migrate-revision migrate-autogenerate demo pi-demo

install:
	$(PIP) install -r requirements.txt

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

migrate-autogenerate:
	$(ALEMBIC) revision --autogenerate -m "$(m)"
