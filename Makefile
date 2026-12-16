PY := .venv/bin/python
.PHONY: up down migrate seed reseed run risk sheets test lint bench

# Create the virtualenv and .env on first use, so a fresh clone needs no extra steps.
.venv/.installed: requirements.txt
	python3.12 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt
	touch $@

.env:
	cp .env.example .env

up: .env .venv/.installed
	docker compose up -d --wait

down:
	docker compose down

migrate: .env .venv/.installed
	$(PY) manage.py migrate

seed:
	$(PY) manage.py seed_demo

# Wipes the demo data first (only allowed when DEBUG=1).
reseed:
	$(PY) manage.py seed_demo --reset

run:
	$(PY) manage.py runserver

risk:
	$(PY) manage.py check_risk

sheets:
	$(PY) manage.py sync_sheets

test:
	.venv/bin/pytest

lint:
	.venv/bin/ruff check .

bench:
	$(PY) scripts/bench.py
