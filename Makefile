.PHONY: up down test lint migrate eval

up:
	docker compose up -d --build

down:
	docker compose down

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

migrate:
	uv run alembic upgrade head

eval:
	uv run python -m evals.run_eval --fake --cases evals/reference_cases --out evals/results
