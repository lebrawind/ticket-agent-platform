.PHONY: up down test lint format run attack eval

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

attack:
	python eval/attack_suite.py

eval:
	python eval/run_rag.py
	python eval/run_decision.py
