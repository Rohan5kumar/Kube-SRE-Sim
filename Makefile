# Makefile for Kube-SRE-Sim v2.0
# ───────────────────────────────

.PHONY: dev test lint docker-build clean help

# Default target
all: help

help:
	@echo "🚀 Kube-SRE-Sim v2.0 Makefile"
	@echo "usage: make <target>"
	@echo ""
	@echo "targets:"
	@echo "  dev           Start API and Dashboard locally"
	@echo "  test          Run all unit and integration tests"
	@echo "  lint          Run ruff for linting and formatting check"
	@echo "  docker-build  Build production Docker image"
	@echo "  docker-up     Launch stack via docker-compose"
	@echo "  clean         Remove cache and temporary files"

dev:
	@echo "Starting API and Dashboard..."
	.venv/bin/python main.py & .venv/bin/streamlit run ui/dashboard.py

test:
	@echo "Running tests..."
	.venv/bin/pytest test_sre.py tests/test_api.py -v --tb=short

lint:
	@echo "Linting with ruff..."
	pip install -q ruff
	ruff check .

docker-build: build
build:
	@echo "Building Docker images..."
	docker compose build

docker-up: up
up:
	@echo "Launching stack..."
	docker compose up -d

clean:
	@echo "Cleaning up..."
	find . -type d -name "__pycache__" -exec rm -rf {} +
	rm -rf .pytest_cache
	rm -f data/*.db
