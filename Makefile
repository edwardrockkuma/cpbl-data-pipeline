.PHONY: up db-up test-py test-api golden

# Optional local overrides (see .env.example). make reads .env and exports
# every variable to the commands below, so uv/pytest and npm/vitest see them in
# os.environ / process.env; docker compose reads the same file on its own.
# Missing .env is fine: every variable has a default. Keep lines as plain
# KEY=value (no quotes, no spaces around =) so both make and compose parse them.
-include .env
export

# Whole local stack: postgres, Airflow (UI 127.0.0.1:8091) and the API
# (127.0.0.1:8090). Builds the airflow and api images when needed.
up:
	./scripts/with-isolated-docker.sh docker compose up -d --build --wait postgres airflow api

db-up:
	./scripts/with-isolated-docker.sh docker compose up -d --wait postgres

test-py:
	cd pipeline && uv run --group airflow pytest

# Uses the cpbl_test database like test-py; do not run both at the same time.
test-api:
	cd api && npm test

# One-off: fetch the official CPBL 2026 figures into the golden JSON (D6).
# Opens www.cpbl.com.tw in headless Chromium; not part of CI. Needs
#   cd pipeline && uv run --group golden playwright install chromium
golden:
	cd pipeline && uv run --group golden python ../scripts/fetch_golden.py tests/golden/cpbl_2026_regular.json
