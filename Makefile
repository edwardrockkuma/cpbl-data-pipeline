.PHONY: db-up test-py

db-up:
	./scripts/with-isolated-docker.sh docker compose up -d --wait postgres

test-py:
	cd pipeline && uv run --group airflow pytest
