[中文](README.md) | [English](README.en.md)

# cpbl-data-pipeline: CPBL pitch-by-pitch data pipeline and advanced stats API

Airflow loads the public pitch-by-pitch data of the Chinese Professional Baseball League (CPBL), 2023–2026, into PostgreSQL idempotently, derives the wOBA weights and the FIP constant from the CPBL's own league environment, and a read-only Fastify API serves leaderboards, players, games and data-quality queries.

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
- **`api/` (Node 24, TypeScript strict)**: Fastify 5 + Kysely. One JSON Schema drives request validation, response serialisation and the OpenAPI document; every table type is declared read-only, so write queries do not compile
- **`db/migrations/`**: plain SQL migrations; Python and Node share one schema definition
- Locally, Docker Compose runs three services: postgres, airflow and api

![Airflow DAG run](docs/images/airflow-dag.png)

## Data source and licence

The data comes from [Rebas Open Data](https://github.com/rebas-tw/rebas.tw-open-data) (public CPBL pitch-by-pitch data compiled by Rebas, 野球革命), licensed under ODC-By 1.0. Every API response of this project carries an `attribution` field with:

```
Data: Rebas Open Data (https://github.com/rebas-tw/rebas.tw-open-data), ODC-By 1.0
```

- **The repo contains no raw data files.** The pipeline downloads them from GitHub Releases at run time; tests use small hand-written fixtures only
- **This is the only source; the official CPBL site is not scraped.** It has no public API and sits behind a CDN that blocks automated clients. Rebas Open Data has a clear licence and includes pitch type, velocity (about 97%) and pitch location
- **Limits of the data**: the upstream data is recorded by hand, and pitch location relies on reading the broadcast feed, so a small number of discrepancies and typos is expected. The rule here is "record and continue": when numbers disagree, an undocumented code appears or a velocity is garbled, the game is still loaded and the issue is written to `raw.data_quality_issue`, queryable through `GET /data-quality`. Only structural errors, such as a missing primary key or a wrong type, reject a game
- This project has no affiliation with Rebas and does not represent it

## Running locally

You need Docker (Compose v2). Every docker command goes through `scripts/with-isolated-docker.sh`: it points `DOCKER_CONFIG` at a temporary directory so Docker does not read your local registry credentials (only public images are used).

```bash
# 1. Start postgres, Airflow and the API (builds the images the first time)
make up

# 2. Airflow UI: http://localhost:8091, user admin; the password is generated when the container is created:
scripts/with-isolated-docker.sh docker compose exec airflow \
  cat /opt/airflow/simple_auth_manager_passwords.json.generated

# 3. Unpause the DAG. It is scheduled daily with catchup off, so unpausing makes Airflow
#    schedule today's run right away; that run is the full load, no manual trigger needed
scripts/with-isolated-docker.sh docker compose exec airflow \
  airflow dags unpause rebas_release_sync
#    To run it again by hand later:
#    scripts/with-isolated-docker.sh docker compose exec airflow airflow dags trigger rebas_release_sync

# 4. Once every task is green (about 3 minutes)
curl 'localhost:8090/leaderboards/batting?season=2026'
open http://localhost:8090/docs   # OpenAPI document
```

- Every published port binds to `127.0.0.1` only: API `8090` (`8080` inside the container, the Cloud Run convention), Airflow UI `8091`, PostgreSQL `5434`. Override with `API_PORT` / `AIRFLOW_UI_PORT` if they are taken
- Optional: set `GITHUB_TOKEN` to raise the GitHub API rate limit
- **Before any data is loaded, the API returns 503 `DATA_NOT_READY`**: the DAG's `diff_against_ingested` task applies the schema; the API does not run migrations. Once the schema exists and until the load finishes, it returns 200 with empty data (`/seasons` returns an empty array, queries for a specific season return 400 unknown season)
- Triggering the DAG again with no new asset stops at `diff_against_ingested`; download, load and stats refresh are all skipped (about 2 seconds)

**A measured run from an empty database** (2026-12-12, local Docker, images already built)

| Step | Result |
|---|---|
| `make up` until all three services are healthy | 16 s |
| Airflow lists the DAG | about 10 s more |
| Full load (16 assets, 1,417 games, 0 rejected) | 2 min 43 s (`list_releases` 3 s, `ingest_asset` × 16 2 min 35 s in total, `refresh_stats` 3 s) |
| Second run (no new data) | 2.2 s, `ingest_asset` and `refresh_stats` skipped |
| Data-quality issues recorded | 1,923 (see below) |

### Tests

```bash
make db-up      # postgres only (tests use the cpbl_test database)
make test-py    # pipeline: pytest, including the Airflow DagBag import test
make test-api   # api: vitest
```

Both suites share `cpbl_test` and each rebuilds its schema, so **do not run them at the same time**. CI (`.github/workflows/ci.yml`) runs them on separate runners, each with its own `postgres:17` service container. The comparison with the official CPBL figures (next section) needs a fully loaded dev database; it is marked `slow` and skipped by default and in CI:

```bash
cd pipeline && uv run pytest -m slow tests/test_golden.py -v
```

## How the advanced stats are defined and validated

### Weights are derived from the CPBL season, not borrowed from MLB

The wOBA weights and the FIP constant are derived every season from that season's CPBL plate-appearance data instead of using MLB or FanGraphs numbers, because the two leagues have different run environments (code in `pipeline/cpbl_pipeline/stats/run_values.py`):

1. **Run expectancy matrix (RE)**: for each "outs × bases" state, how many more runs the half-inning scores on average. Home half-innings from the 9th on are left out, because a walk-off ends the half-inning early
2. **Run value of each plate appearance**: RE of the state after − RE of the state before + runs scored on the play
3. **Linear weights**: the average run value of each event (walk, hit by pitch, single, double, triple, home run) minus that of an out, then multiplied by one scale factor so the league wOBA equals the league on-base percentage
4. **FIP constant**: makes the league FIP equal the league ERA

```
wOBA = (wBB·(BB−IBB) + wHBP·HBP + w1B·1B + w2B·2B + w3B·3B + wHR·HR) / (AB + BB − IBB + SF + HBP)
FIP  = (13·HR + 3·(BB + HBP) − 2·K) / IP + FIP constant
```

Every formula has a unit test whose answer can be worked out by hand (`pipeline/tests/test_run_values.py`). For example, the FIP-constant fixture: 18 innings, 8 earned runs, 2 home runs, 6 walks, 1 hit batter, 12 strikeouts → league ERA 4, constant = 4 − (13×2 + 3×7 − 2×12)/18 = 49/18 ≈ 2.722.

**Derived values**

| Season | wBB | wHBP | w1B | w2B | w3B | wHR | Scale | League wOBA | FIP constant | RE(0 outs, empty) |
|---|---|---|---|---|---|---|---|---|---|---|
| 2023 | 0.755 | 0.779 | 0.944 | 1.375 | 1.592 | 2.182 | 1.257 | 0.329 | 3.122 | 0.473 |
| 2024 | 0.752 | 0.797 | 0.955 | 1.325 | 1.799 | 2.144 | 1.240 | 0.330 | 3.247 | 0.472 |
| 2025 | 0.721 | 0.732 | 0.921 | 1.425 | 1.763 | 2.308 | 1.320 | 0.320 | 2.997 | 0.453 |
| 2026 | 0.764 | 0.787 | 0.952 | 1.379 | 1.979 | 2.295 | 1.356 | 0.319 | 2.869 | 0.420 |

They match MLB's order of magnitude (wBB about 0.7, wHR about 2.0, FIP constant 3.1–3.2, RE(0,0) about 0.5). The CPBL run environment is slightly lower, so RE(0,0) and the FIP constant are a bit smaller.

**2026 run expectancy matrix** (rows: outs; columns: bases, 1st +1, 2nd +2, 3rd +4)

| Outs \ Bases | 0 empty | 1 1st | 2 2nd | 3 1st-2nd | 4 3rd | 5 1st-3rd | 6 2nd-3rd | 7 loaded |
|---|---|---|---|---|---|---|---|---|
| 0 | 0.420 | 0.772 | 1.043 | 1.369 | 1.373 | 1.635 | 2.127 | 2.403 |
| 1 | 0.218 | 0.445 | 0.647 | 0.847 | 1.009 | 1.207 | 1.221 | 1.547 |
| 2 | 0.076 | 0.172 | 0.297 | 0.411 | 0.365 | 0.393 | 0.590 | 0.724 |

### Comparison with the official CPBL figures

The reference for correctness is the 2026 regular season from the official CPBL site's full stats search. A one-off script (`scripts/fetch_golden.py`, which opens the normal pages with Playwright; not part of the DAG or CI) saved the official default list (players with enough plate appearances / innings to qualify) to `pipeline/tests/golden/cpbl_2026_regular.json`, and slow tests compare it metric by metric.

- All 23 qualified batters and 13 qualified pitchers matched by name + team (the two sides use different player ids)
- Our values, rounded to the decimals the official table shows, must be equal; FIP is allowed ±0.010

| Metric | Batters | Pitchers |
|---|---|---|
| AVG / OBP / SLG | 22/23 | — |
| ERA | — | 12/13 |
| WHIP | — | 12/13 |
| K% | 23/23 | 13/13 |
| BB% | 23/23 (12/23 before aligning the definition) | 13/13 |
| BABIP | 22/23 | 9/13 |
| FIP (±0.010) | — | 13/13 |

**Every remaining difference traces back to the data, not the formulas.** These players' games have no reconciliation issue between Rebas's box score and its plate-appearance log; the difference is between the Rebas record and the official one. For example, Rebas records 96 hits for one batter and the official table 97; Rebas records 40 earned runs for one pitcher and the official table 39. For 3 more pitchers' BABIP, hits, home runs, strikeouts, walks and batters faced are all equal, but the official value implies a denominator 1–2 smaller than ours; the official site does not publish pitcher at-bats or sacrifice flies, so it cannot be traced further. Each difference is listed in the test's `KNOWN_DIFFERENCES` with its evidence; if one of them stops differing, the test fails, so the list cannot go stale.

**Differences are explained, never fitted.** The weights and the constant are derived from league data and are not tuned to match the official numbers.

**wOBA has no official value to compare with**: the CPBL advanced-stats site only publishes percentile ranks, not raw values. Three things support our wOBA instead: hand-calculated unit tests, the league-weighted average equalling the league wOBA used in the derivation, and a correlation of 0.991–0.994 between our per-PA RE24 and the RE24 published upstream (23–27 thousand plate appearances per season, 2023–2026).

### Decisions made while loading and computing

- **BB% follows the official CPBL definitions**: batters `BB% = (BB − IBB) / PA`, pitchers `BB% = BB / BF` (intentional walks included). The official batter and pitcher tables already use different definitions: for a 2026 batter with 47 walks, 4 of them intentional, and 378 plate appearances, the official BB% is 11.38 = 43/378. With this definition batters went from 12/23 to 23/23; taking intentional walks out for pitchers too would leave only 10/13. Note that this differs from FanGraphs' BB%, which includes intentional walks
- **Result code `''` is not a plate appearance, and `SH_FC` is not an at-bat**: neither code is in the upstream documentation. After the first full load there were 1,005 batter box-score mismatches; 917 of them were plate appearances, all "we count more". Tracing them showed that `''` is mostly a plate appearance cut short when a runner is picked off or caught stealing to end the half-inning, which the rules do not count as a plate appearance; `SH_FC` is a sacrifice bunt where the defence goes for the lead runner, which is never an at-bat however it is fielded. After the fix the batter mismatches dropped to 21
- **Bases are treated as empty after a home run**: in the upstream data, all 1,373 home runs of 2023–2026 record "bases after the plate appearance" as a runner on first; 1,357 of them have a following plate appearance in the same half-inning, and every one of those starts with the bases empty. Using the raw value inflates wHR by about 0.28 (2026: 2.58 → 2.30). The fix lives only in the calculation; the database keeps the upstream value, so a later upstream fix or a comparison against the upstream data is not confused
- **Inconsistent data is recorded and loading continues**: see "Limits of the data" above
- **One transaction per game**: the write functions require a connection with no uncommitted work and fail otherwise, instead of committing the caller's work for it. An earlier version committed silently; when a sync crashed halfway, the asset was taken as loaded and its remaining games were never retried. When the same game appears in several releases, the one published later wins, regardless of the order they are processed in

**Data-quality issues recorded so far** (after a full load from an empty database)

| Type (`issue_type`) | Count | Notes |
|---|---|---|
| `unknown_pitch_type` | 1,077 | all `SW` in 2026, not in the upstream documentation |
| `unknown_result_code` | 776 | undocumented codes such as `''`, `SH_E`, `SH_FC`, `SF_E`, `GIDP_E` |
| `invalid_velocity` | 35 | garbled or outside 50–170 km/h, stored as NULL |
| `batter_box_mismatch` | 21 | plate-appearance totals disagree with the box score |
| `score_mismatch` | 7 | |
| `pitcher_box_mismatch` | 5 | |
| `duplicate_box_row` | 2 | the same pitcher appears twice in a box score |

## Deploying to GCP

The project is not actually deployed (Cloud Composer's monthly fee is not worth it for a portfolio project); below is the mapping. The API container already meets Cloud Run's requirements: it listens on the `PORT` environment variable (default 8080), runs as a non-root user and its multi-stage build ships production dependencies only, so it can be deployed as is.

| Local | GCP | What changes |
|---|---|---|
| Airflow standalone in one container (LocalExecutor) | **Option A: Cloud Composer 3** (managed Airflow) | Put the DAG and the `cpbl_pipeline` package in Composer's bucket or install it as a PyPI package; store the `cpbl_db` connection in Secret Manager. Least effort, but from several hundred US dollars a month, even for one DAG run a day |
| | **Option B: self-hosted on a small Compute Engine VM** | Reuses the same compose file and images, tens of US dollars a month. The cost is doing upgrades, backups and monitoring yourself; standalone is officially meant for development, so production should split into api-server / scheduler / dag-processor |
| PostgreSQL 17 container | **Cloud SQL for PostgreSQL 17** | Turn on automated backups; give the API a separate account with `SELECT` only; Cloud Run connects through the Cloud SQL connector |
| Fastify API container | **Cloud Run** | Deploy the existing image; inject `DATABASE_URL` from Secret Manager; scales to zero, so idle time costs no compute |
| Assets downloaded to a temp directory | **Cloud Storage** | Store each asset in a bucket before reading it, keeping the raw file of every load so a rerun does not download again |
| `.env` / compose environment variables | **Secret Manager** | `GITHUB_TOKEN`, database passwords |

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
│   └── tests/                  # pytest; golden/ holds the official figures
├── api/
│   ├── Dockerfile              # multi-stage build, deployable to Cloud Run as is
│   ├── src/routes/             # seasons, leaderboards, players, games, data-quality
│   └── test/                   # vitest
└── .github/workflows/ci.yml
```

**API endpoints** (full parameters and response formats at `http://localhost:8090/docs`)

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
