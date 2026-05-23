.PHONY: help install dev test lint typecheck format clean bench docker docker-down ci

# ─── Default ──────────────────────────────────────────────
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-18s\033[0m %s\n", $$1, $$2}'

# ─── Development ──────────────────────────────────────────
install: ## Install package in editable mode with all extras
	pip install -e ".[dev,api,all]"

dev: ## Start API server in dev mode (auto-reload)
	RAZOR_LOG_LEVEL=debug python -m uvicorn razor.api.server:app --host 0.0.0.0 --port 8000 --reload

# ─── Quality ──────────────────────────────────────────────
test: ## Run all tests
	python -m pytest tests/ -v --tb=short

test-cov: ## Run tests with coverage report
	python -m pytest tests/ -v --tb=short --cov=razor --cov-report=term-missing --cov-report=html

lint: ## Lint with ruff
	ruff check razor/ tests/

format: ## Format code with ruff
	ruff format razor/ tests/
	ruff check razor/ tests/ --fix

typecheck: ## Type check with mypy
	mypy razor/ --ignore-missing-imports --no-strict-optional

# ─── Benchmarks ───────────────────────────────────────────
bench: ## Run performance benchmarks
	python scripts/benchmark.py

# ─── Docker ───────────────────────────────────────────────
docker: ## Build and start production container
	docker compose up -d --build

docker-dev: ## Start dev container with hot-reload
	docker compose --profile dev up -d --build

docker-down: ## Stop all containers
	docker compose down

docker-logs: ## Tail API container logs
	docker compose logs -f api

# ─── CI (local) ──────────────────────────────────────────
ci: lint typecheck test ## Run full CI pipeline locally
	@echo "✅ CI passed"

# ─── Cleanup ─────────────────────────────────────────────
clean: ## Remove build artifacts, caches, coverage
	rm -rf build/ dist/ *.egg-info .mypy_cache .pytest_cache .ruff_cache htmlcov/ .coverage
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

# ─── Release ──────────────────────────────────────────────
version: ## Bump version (major/minor/patch)
	@current=$$(grep 'version' pyproject.toml | head -1 | sed 's/.*"\(.*\)"/\1/'); \
	echo "Current version: $$current"; \
	echo "Usage: make version-bump V=minor"

version-bump: ## Bump version — make version-bump V=minor
	python scripts/bump_version.py $(V)
