.PHONY: db-up test-py test-api golden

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
