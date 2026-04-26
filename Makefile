# ─────────────────────────────────────────────────────────────────────────────
# Makefile — AI Financial Copilot v2
# Usage: make <target>
# ─────────────────────────────────────────────────────────────────────────────

.PHONY: help install dev db-up db-down db-reset migrate seed test lint fmt clean

# ── Meta ──────────────────────────────────────────────────────────────────────
help:
	@echo ""
	@echo "  AI Financial Copilot v2 — Developer Commands"
	@echo "  ─────────────────────────────────────────────"
	@echo "  make install    Install backend + frontend dependencies"
	@echo "  make dev        Start backend (uvicorn) + frontend (next dev)"
	@echo "  make db-up      Start PostgreSQL + pgAdmin via Docker Compose"
	@echo "  make db-down    Stop database containers"
	@echo "  make db-reset   Drop all tables and re-run migrations"
	@echo "  make migrate    Run Alembic migrations (upgrade head)"
	@echo "  make seed       Seed database with demo data"
	@echo "  make test       Run backend test suite with coverage"
	@echo "  make lint       Run ruff linter"
	@echo "  make fmt        Auto-format with ruff + isort"
	@echo "  make clean      Remove cache files"
	@echo ""

# ── Install ───────────────────────────────────────────────────────────────────
install:
	cd backend && pip install -r requirements.txt
	cd frontend && npm install

# ── Development servers ───────────────────────────────────────────────────────
dev-backend:
	cd backend && uvicorn main:app --reload --host 0.0.0.0 --port 8000

dev-frontend:
	cd frontend && npm run dev

dev:
	@echo "Starting backend and frontend in parallel…"
	$(MAKE) -j2 dev-backend dev-frontend

# ── Database ──────────────────────────────────────────────────────────────────
db-up:
	docker compose up -d db pgadmin
	@echo "PostgreSQL running on localhost:5432"
	@echo "pgAdmin running on http://localhost:5050"

db-down:
	docker compose down

db-reset:
	cd backend && alembic downgrade base
	cd backend && alembic upgrade head
	@echo "Database reset complete."

migrate:
	cd backend && alembic upgrade head

migration:
	@read -p "Migration message: " msg; \
	cd backend && alembic revision --autogenerate -m "$$msg"

seed:
	python scripts/seed_db.py

# ── Testing ───────────────────────────────────────────────────────────────────
test:
	cd backend && pytest

test-verbose:
	cd backend && pytest -v

test-cov:
	cd backend && pytest --cov=. --cov-report=html
	@echo "Coverage report: backend/htmlcov/index.html"

# ── Code quality ──────────────────────────────────────────────────────────────
lint:
	cd backend && ruff check .

fmt:
	cd backend && ruff check --fix . && ruff format .

# ── Cleanup ───────────────────────────────────────────────────────────────────
clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .ruff_cache  -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name htmlcov      -exec rm -rf {} + 2>/dev/null || true
	find . -name .coverage -delete
	@echo "Clean complete."
