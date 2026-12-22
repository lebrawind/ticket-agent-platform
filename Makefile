.PHONY: up down test lint format run

up:
	docker compose up -d postgres redis

down:
	docker compose down

run:
	uvicorn app.main:app --reload

test:
	pytest

lint:
	ruff check app tests

format:
	ruff format app tests
