.DEFAULT_GOAL := help
PY ?= python3
VENV ?= .venv
BIN := $(VENV)/bin

.PHONY: help install run lint format typecheck test cov check clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

install: ## Create .venv and install callprobe with dev tools and git hooks
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q -e ".[dev]"
	$(BIN)/pre-commit install

run: ## Start the page with a tunnel for Vobiz (needs .env and cloudflared)
	PYTHONPATH=src $(BIN)/python -m callprobe --tunnel

lint: ## Lint with ruff
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format: ## Format and autofix with ruff
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .

typecheck: ## Type check with mypy (strict)
	$(BIN)/mypy

test: ## Run the test suite (no credentials needed)
	$(BIN)/pytest -q

cov: ## Run tests with a coverage report
	$(BIN)/pytest --cov --cov-report=term-missing:skip-covered

check: lint typecheck test ## Everything CI runs

clean: ## Remove caches and build output
	rm -rf build dist .mypy_cache .pytest_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
