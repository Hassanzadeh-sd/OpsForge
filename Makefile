.PHONY: help venv install install-dev test lint compileall web-install web-build verify run quickstart docker-build clean

help:
	@echo "OpsForge developer commands"
	@echo "  make venv         create .venv with the locked runtime dependencies"
	@echo "  make install-dev  add pytest and ruff to .venv"
	@echo "  make test         run the Python test suite (pytest)"
	@echo "  make lint         run ruff over the Python code"
	@echo "  make compileall   byte-compile every Python module (import smoke test)"
	@echo "  make web-install  install console dependencies (npm ci)"
	@echo "  make web-build    type-check and build the console into frontend/dist"
	@echo "  make verify       everything CI runs: lint, compileall, test, web build"
	@echo "  make run          start the full local service group on 127.0.0.1:8080"
	@echo "  make quickstart   one-click local deployment (Docker when available)"
	@echo "  make docker-build build the backend-runtime container image"
	@echo "  make clean        remove caches and the local virtual environment"

venv:
	python3 -m venv .venv
	.venv/bin/python -m pip install --upgrade pip
	.venv/bin/python -m pip install --require-hashes -r requirements.lock

install-dev:
	.venv/bin/python -m pip install pytest ruff

test:
	.venv/bin/python -m pytest tests

lint:
	.venv/bin/python -m ruff check .

compileall:
	.venv/bin/python -m compileall -q backend agents mcp_servers cmdb cloud a2a openwebui

web-install:
	npm --prefix frontend/modern ci --no-audit --no-fund

web-build:
	npm --prefix frontend/modern run build

verify: lint compileall test web-build

run:
	.venv/bin/python scripts/run_local_stack.py --host 127.0.0.1 --api-port 8080

quickstart:
	./scripts/quickstart.sh

docker-build:
	docker build --target backend-runtime -t opsforge-local:latest .

clean:
	rm -rf .venv .pytest_cache .ruff_cache .mypy_cache
	find . -name "__pycache__" -type d -prune -exec rm -rf {} +
