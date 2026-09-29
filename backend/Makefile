# Virtualenv lookup: backend/.venv, backend/.venv313, then the repo root equivalents.
VENV ?= $(firstword $(wildcard .venv .venv313 ../.venv ../.venv313))
PYTHON=$(VENV)/bin/python
UVICORN=$(VENV)/bin/uvicorn
ALEMBIC=$(VENV)/bin/alembic
PIP=$(VENV)/bin/pip

.PHONY: install run test compile seed migrate migrate-down migrate-revision demo pi-demo

install:
	$(PIP) install -r requirements.txt

run:
	$(UVICORN) main:app --reload --host 0.0.0.0 --port 8000

test:
	$(PYTHON) -m pytest -q

compile:
	$(PYTHON) -m compileall -q main.py app scripts tests migrations

seed:
	$(PYTHON) -m scripts.seed_demo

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
