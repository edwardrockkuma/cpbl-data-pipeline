[中文](README.md) | [English](README.en.md)

# cpbl-data-pipeline: CPBL pitch-by-pitch data pipeline and advanced stats API

Airflow loads the public pitch-by-pitch data of the Chinese Professional Baseball League (CPBL), 2023–2026, into PostgreSQL, derives the wOBA weights and the FIP constant from the CPBL's own league environment, and a read-only Fastify API serves leaderboards, players, games and data-quality queries. The API ships with Swagger UI and an OpenAPI spec, so it can be tried out in the browser and a frontend can generate its types from the spec.

## Highlights

- **Rerunnable and incremental**: each upstream asset is recorded with its SHA-256 and the time its load completed. The DAG runs daily and, when there is no new data, stops right after the comparison (about 2 seconds). Each game is one transaction, so a failed run leaves no half-written data behind
- **Weights derived from the plate-appearance log**: a run expectancy matrix yields each season's wOBA weights and FIP constant. The 2026 FIP constant is 2.869, 0.2–0.3 below the MLB value (3.1–3.2) that is often reused as is; copying it would push every pitcher's FIP too high
- **Validated against the official CPBL figures**: 23 qualified batters and 13 qualified pitchers compared metric by metric; every mismatch is traced to its cause and recorded, with its evidence, in the tests
- **Data-quality issues are recorded, not fatal**: the upstream data is recorded by hand; totals that disagree, undocumented codes and unparseable velocities go to a data-quality table and the game is still loaded. Full load: 1,417 games, 0 rejected
- **Tests and CI**: every formula has a unit test whose answer can be worked out by hand; pytest and vitest run on GitHub Actions, each with its own PostgreSQL service container

```bash
curl 'localhost:8090/leaderboards/batting?season=2026&sort=woba&limit=1'
```

```json
{
  "data": [
    {
      "playerId": "OqNVW",
      "name": "張育成",
      "g": 104, "pa": 431, "ab": 362, "h": 103, "hr": 16, "bb": 55, "ibb": 5, "so": 76,
      "avg": 0.2845303867403315,
      "obp": 0.38979118329466356,
      "slg": 0.4696132596685083,
      "babip": 0.3175182481751825,
      "kPct": 0.17633410672853828,
      "bbPct": 0.11600928074245939,
      "woba": 0.40779424715791035
    }
  ],
  "attribution": "Data: Rebas Open Data (https://github.com/rebas-tw/rebas.tw-open-data), ODC-By 1.0"
}
```

(Some counting fields are left out of the example; each row of the real response has 31 fields.)

## Architecture

```mermaid
flowchart LR
    GH["GitHub Releases<br/>rebas-tw/rebas.tw-open-data<br/>(.zip, one JSON per game)"]

    subgraph Airflow["Airflow 3.4 (DAG rebas_release_sync, daily)"]
        direction TB
        L[list_releases] --> D{diff_against_ingested<br/>any new asset?}
        D -->|yes| I["ingest_asset × N<br/>one at a time, by publish time"]
        I --> R[refresh_stats]
        D -->|no| S[everything else skipped]
    end

    subgraph PG["PostgreSQL 17 (database cpbl)"]
        direction TB
        RAW["raw: ingested assets,<br/>data-quality issues"]
        CORE["core: games, players, box scores,<br/>plate appearances, pitches, runners"]
        STATS["stats: league constants,<br/>batting/pitching seasons, arsenal, zones"]
    end

    API["Fastify API (read-only)<br/>127.0.0.1:8090, OpenAPI at /docs"]

    GH -->|httpx download| I
    I -->|"parse → reconcile → one transaction per game"| RAW
    I --> CORE
    R --> STATS
    CORE --> API
    STATS --> API
    RAW --> API
```

- **`pipeline/` (Python 3.12)**: all logic lives in the `cpbl_pipeline` package, which does not import Airflow; the DAG only orchestrates. The logic can be tested with plain pytest and run outside Airflow with `python -m cpbl_pipeline sync`
- **`api/` (Node 24, TypeScript strict)**: Fastify 5 + Kysely
- **`db/migrations/`**: plain SQL migrations; Python and Node share one schema definition
- Locally, Docker Compose runs three services: postgres, airflow and api

![Airflow DAG run](docs/images/airflow-dag.png)

## How the advanced stats are computed

The wOBA weights and the FIP constant are derived every season from that season's CPBL plate-appearance data because the run environment differs between leagues and between seasons (code in `pipeline/cpbl_pipeline/stats/run_values.py`):

1. **Run expectancy matrix (RE)**: for each "outs × bases" state, how many more runs the half-inning scores on average. Home half-innings from the 9th on are left out, because a walk-off ends the half-inning early
2. **Run value of each plate appearance**: RE of the state after − RE of the state before + runs scored on the play
3. **Linear weights**: the average run value of each event (walk, hit by pitch, single, double, triple, home run) minus that of an out, then multiplied by one scale factor so the league wOBA equals the league on-base percentage
4. **FIP constant**: makes the league FIP equal the league ERA

```
wOBA = (wBB·(BB−IBB) + wHBP·HBP + w1B·1B + w2B·2B + w3B·3B + wHR·HR) / (AB + BB − IBB + SF + HBP)
FIP  = (13·HR + 3·(BB + HBP) − 2·K) / IP + FIP constant
```

| Season | wBB | wHBP | w1B | w2B | w3B | wHR | Scale | League wOBA | FIP constant | RE(0 outs, empty) |
|---|---|---|---|---|---|---|---|---|---|---|
| 2023 | 0.755 | 0.779 | 0.944 | 1.375 | 1.592 | 2.182 | 1.257 | 0.329 | 3.122 | 0.473 |
| 2024 | 0.752 | 0.797 | 0.955 | 1.325 | 1.799 | 2.144 | 1.240 | 0.330 | 3.247 | 0.472 |
| 2025 | 0.721 | 0.732 | 0.921 | 1.425 | 1.763 | 2.308 | 1.320 | 0.320 | 2.997 | 0.453 |
| 2026 | 0.764 | 0.787 | 0.952 | 1.379 | 1.979 | 2.295 | 1.356 | 0.319 | 2.869 | 0.420 |

They match MLB's order of magnitude (wBB about 0.7, wHR about 2.0, FIP constant 3.1–3.2, RE(0,0) about 0.5). The CPBL run environment is slightly lower, so RE(0,0) and the FIP constant are a bit smaller.

## How they are validated

The reference for correctness is the 2026 regular season from the official CPBL site's full stats search. A one-off script (`scripts/fetch_golden.py`, using Playwright) saved the qualified batters and pitchers to a local JSON file, and tests compare them metric by metric: our values, rounded to the decimals the official table shows, must be equal; FIP is allowed ±0.010. The official figures are not ours to redistribute, so that file is not in the repo; the table shows the result against the figures fetched on 2026-12-11.

| Metric | Batters | Pitchers |
|---|---|---|
| AVG / OBP / SLG | 22/23 | — |
| ERA | — | 12/13 |
| WHIP | — | 12/13 |
| K% | 23/23 | 13/13 |
| BB% | 23/23 (12/23 before aligning the definition) | 13/13 |
| BABIP | 22/23 | 9/13 |
| FIP (±0.010) | — | 13/13 |

- **Every mismatch was traced**: most come from the Rebas record differing from the official one, for example 96 hits for one batter in Rebas against 97 officially. For 3 pitchers' BABIP every count is equal, but the official value implies a denominator 1–2 smaller than ours; the official site does not publish pitcher at-bats or sacrifice flies, so these cannot be traced further
- **The list of differences cannot go stale**: each one is listed with its evidence in the test's `KNOWN_DIFFERENCES`; if one of them stops differing, the test fails
- **wOBA has no official value to compare with** (the CPBL advanced-stats site only publishes percentile ranks). Three things support it instead: hand-calculated unit tests, the league-weighted average equalling the league wOBA used in the derivation, and a correlation of 0.991–0.994 between our per-PA RE24 and the RE24 published upstream (23–27 thousand plate appearances per season, 2023–2026)

## Problems found in the data

- **Bases after a home run**: all 1,373 upstream home runs record "bases after the plate appearance" (`endBases`) as a runner on first, which seems slightly at odds with the field definition (the base state once the plate appearance ends): the next plate appearance in the same half-inning always starts with the bases empty. Taken as is, it raises the 2026 wHR by about 0.28. The fix lives only in the calculation; the database keeps the upstream value
- **Undocumented result codes**: `''` (a runner picked off or caught stealing ends the half-inning before the batter finishes) is not a plate appearance, and `SH_FC` (a sacrifice bunt where the defence goes for the lead runner) is not an at-bat. After the fix, batters whose plate-appearance totals disagree with the box score dropped from 1,005 to 21
- **BB% definitions**: intentional walks are taken out for batters but not for pitchers, matching the official CPBL site
- **Writes never commit for the caller**: the write functions require a connection with no uncommitted work and fail otherwise. An earlier version committed silently; when a sync crashed halfway, the asset was taken as loaded and its remaining games were never retried
- **The same game in several releases**: the one published later wins, regardless of processing order

A full load records 1,923 data-quality issues (for example the pitch type `SW`, undocumented upstream, throughout 2026, and velocities that cannot be parsed or fall outside 50–170 km/h), queryable through `GET /data-quality`.

## Data source and licence

The data comes from [Rebas Open Data](https://github.com/rebas-tw/rebas.tw-open-data) (public CPBL pitch-by-pitch data compiled by Rebas, 野球革命), licensed under ODC-By 1.0. Every API response of this project carries an `attribution` field with:

```
Data: Rebas Open Data (https://github.com/rebas-tw/rebas.tw-open-data), ODC-By 1.0
```

- **The repo contains no raw data files.** The pipeline downloads them from GitHub Releases at run time; tests use small hand-written fixtures only. The official CPBL figures are not included either; only a few are quoted, in test comments and here, to explain differences
- **Limits of the data**: the upstream data is recorded by hand, and pitch location relies on reading the broadcast feed, so a small number of discrepancies and typos is expected. Only structural errors, such as a missing primary key or a wrong type, reject a game; everything else is recorded and the game is loaded
- This project has no affiliation with Rebas and does not represent it

## Running locally

You need Docker (Compose v2). Docker commands go through `scripts/with-isolated-docker.sh`, which keeps Docker from reading your local registry credentials (only public images are used).

```bash
# 1. Start postgres, Airflow and the API (builds the images the first time)
make up

# 2. Airflow UI: http://localhost:8091, user admin; the password is generated when the container is created:
scripts/with-isolated-docker.sh docker compose exec airflow \
  cat /opt/airflow/simple_auth_manager_passwords.json.generated

# 3. Unpause the DAG. Airflow schedules today's run right away; that run is the full load
scripts/with-isolated-docker.sh docker compose exec airflow \
  airflow dags unpause rebas_release_sync

# 4. Once every task is green (about 3 minutes)
curl 'localhost:8090/leaderboards/batting?season=2026'
open http://localhost:8090/docs   # OpenAPI document
```

Every published port binds to `127.0.0.1` only: API `8090`, Airflow UI `8091`, PostgreSQL `5434`. Optional settings (`GITHUB_TOKEN`, ports, database URLs) are listed in `.env.example`; copy it to `.env` and both `docker compose` and `make` read it. Every setting has a default.

### Tests

```bash
make db-up      # postgres only (tests use the cpbl_test database)
make test-py    # pipeline: pytest, including the Airflow DagBag import test
make test-api   # api: vitest
```

The comparison with the official figures needs a fully loaded dev database and your own copy of the official figures (not included in the repo). It is marked `slow` and skipped by default and in CI, and it also skips itself when the file is missing:

```bash
(cd pipeline && uv run --group golden playwright install chromium)  # first time only
make golden   # fetches once from the CPBL site into pipeline/tests/golden/ (git-ignored)
cd pipeline && uv run pytest -m slow tests/test_golden.py -v
```

## API endpoints

Interactive documentation (Swagger UI) is at `http://localhost:8090/docs`, where every endpoint can be tried out. The machine-readable OpenAPI spec is at `/docs/json`: a frontend can generate its types from it with a tool such as openapi-typescript, and AI coding agents can read it directly. The spec, request validation and response serialisation share one JSON Schema, so the documentation cannot drift from the actual behaviour.

| Endpoint | Purpose |
|---|---|
| `GET /seasons` | Which seasons exist and how many games of each kind |
| `GET /leaderboards/batting`, `/leaderboards/pitching` | Leaderboards; `sort` is whitelisted, `minPA` / `minIP` default to the qualifying plate appearances / innings |
| `GET /players/:playerId` | A player's season lines and previous names |
| `GET /players/:playerId/arsenal` | A pitcher's usage, average / max velocity and whiff rate per pitch type |
| `GET /players/:playerId/zones` | Pitch location distribution (3×3 strike zone plus four outside zones) and whiffs |
| `GET /games`, `/games/:gameId` | Game list; one game's box score, plate appearances and pitches |
| `GET /data-quality` | Data-quality issues recorded during loading |

Bad query parameters (an unknown season, a `sort` outside the whitelist, a negative `minPA`, an unknown parameter) always return 400 with `{ "error": { "code", "message" } }`, never a 500 or an SQL error.

## Project structure

```
.
├── docker-compose.yml          # postgres, airflow, api
├── Makefile                    # up, db-up, test-py, test-api, golden
├── scripts/
│   ├── with-isolated-docker.sh # isolates DOCKER_CONFIG; every docker command goes through it
│   └── fetch_golden.py         # one-off: fetch the official CPBL 2026 figures
├── docker/postgres-init.sql    # creates the cpbl, cpbl_test and airflow databases
├── db/migrations/              # plain SQL migrations shared by Python and Node
├── pipeline/
│   ├── Dockerfile              # apache/airflow:3.4.0-python3.12 + cpbl_pipeline
│   ├── dags/rebas_release_sync.py
│   ├── cpbl_pipeline/          # logic that does not import Airflow
│   │   ├── releases.py         # list the releases' .zip assets, classify the game kind
│   │   ├── fetch.py            # download, SHA-256, read per-game JSON from the zip in memory only
│   │   ├── parse.py            # structural validation
│   │   ├── players.py          # map names back to player ids
│   │   ├── reconcile.py        # plate-appearance totals against the box score
│   │   ├── load.py             # replace-one-game writes (one transaction per game)
│   │   ├── sync.py             # decide which assets to process and chain the steps above
│   │   └── stats/              # RE, linear weights, FIP constant, season stats, zones
│   └── tests/                  # pytest
├── api/
│   ├── Dockerfile              # multi-stage build, non-root
│   ├── src/routes/             # seasons, leaderboards, players, games, data-quality
│   └── test/                   # vitest
└── .github/workflows/ci.yml
```
