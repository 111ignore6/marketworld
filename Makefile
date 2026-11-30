.PHONY: install test lint typecheck check run

install:
	python -m pip install -e ".[dev]"

test:
	python -m pytest

lint:
	ruff check .

typecheck:
	mypy

check: lint typecheck test

run:
	uvicorn marketworld.api.app:app --host 127.0.0.1 --port 8000
