[中文](README.md) | [English](README.en.md)

# cpbl-data-pipeline：中職逐球資料管線與進階數據 API

用 Airflow 把中華職棒 2023–2026 的公開逐球資料冪等地載進 PostgreSQL，以中職自己的聯盟環境推導 wOBA 權重與 FIP 常數，再由唯讀的 Fastify API 提供排行榜、球員、比賽與資料品質查詢。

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

（範例省略了部分計數欄位；實際回應每列有 31 個欄位。）

## 架構

```mermaid
flowchart LR
    GH["GitHub Releases<br/>rebas-tw/rebas.tw-open-data<br/>(.zip，每場一個 JSON)"]

    subgraph Airflow["Airflow 3.4（DAG rebas_release_sync，每日）"]
        direction TB
        L[list_releases] --> D{diff_against_ingested<br/>有沒有新 asset}
        D -->|有| I["ingest_asset × N<br/>依發布時間一次一個"]
        I --> R[refresh_stats]
        D -->|沒有| S[其餘全部跳過]
    end

    subgraph PG["PostgreSQL 17（database cpbl）"]
        direction TB
        RAW["raw：已載入的 asset、<br/>資料品質問題"]
        CORE["core：比賽、球員、box score、<br/>打席、逐球、跑者"]
        STATS["stats：聯盟常數、<br/>打者／投手季統計、球種、九宮格"]
    end

    API["Fastify API（唯讀）<br/>127.0.0.1:8090，/docs 有 OpenAPI"]

    GH -->|httpx 下載| I
    I -->|"解析 → 對帳 → 一場一個 transaction"| RAW
    I --> CORE
    R --> STATS
    CORE --> API
    STATS --> API
    RAW --> API
```

- **`pipeline/`（Python 3.12）**：所有邏輯在不 import Airflow 的 `cpbl_pipeline` 套件，DAG 只負責編排。這樣邏輯可以直接用 pytest 測，也能用 `python -m cpbl_pipeline sync` 在 Airflow 之外跑
- **`api/`（Node 24、TypeScript strict）**：Fastify 5 ＋ Kysely。同一份 JSON Schema 同時做請求驗證、回應序列化與 OpenAPI 文件；資料表型別全部宣告成唯讀，寫入語法編譯不過
- **`db/migrations/`**：純 SQL migration，Python 與 Node 共用同一份 schema 定義
- 本機用 Docker Compose 跑 postgres、airflow、api 三個服務

![Airflow DAG 執行畫面](docs/images/airflow-dag.png)

## 資料來源與授權

資料來自 [Rebas Open Data](https://github.com/rebas-tw/rebas.tw-open-data)（野球革命整理的中職公開逐球資料），以 ODC-By 1.0 授權。本專案的每個 API 回應都帶 `attribution` 欄位，內容是：

```
Data: Rebas Open Data (https://github.com/rebas-tw/rebas.tw-open-data), ODC-By 1.0
```

- **repo 不收錄任何原始資料檔**。管線執行時才從 GitHub Releases 下載；測試只用手寫的小 fixture
- **只用這一個來源，不爬中職官網**。官網沒有公開 API，前面還有 CDN 擋自動化程式；Rebas Open Data 授權清楚，而且有球種、球速（約 97%）、進壘座標
- **資料的限制**：上游資料是人工記錄的，進壘位置靠判讀轉播畫面，難免有少量偏差或打錯的值。本專案的原則是「記錄並繼續」：數字對不上、出現文件外的代碼、球速亂碼時，比賽照常載入，問題寫進 `raw.data_quality_issue`，可以用 `GET /data-quality` 查；只有缺主鍵、型別錯這類結構錯誤才拒收該場
- 本專案與野球革命沒有任何關係，也不代表其立場

## 本機啟動

需要 Docker（Compose v2）。所有 docker 指令都經過 `scripts/with-isolated-docker.sh`：它把 `DOCKER_CONFIG` 指到一個暫存目錄，讓 Docker 不讀你本機的 registry 憑證（這裡只用公開映像）。

```bash
# 1. 啟動 postgres、Airflow、API（第一次會 build 映像）
make up

# 2. Airflow UI：http://localhost:8091，帳號 admin，密碼在容器建立時自動產生：
scripts/with-isolated-docker.sh docker compose exec airflow \
  cat /opt/airflow/simple_auth_manager_passwords.json.generated

# 3. 啟用 DAG。DAG 是每日排程、catchup 關閉，啟用後 Airflow 會馬上排一次當天的執行，
#    這一次就是全量載入，不需要再手動觸發
scripts/with-isolated-docker.sh docker compose exec airflow \
  airflow dags unpause rebas_release_sync
#    之後要手動跑一次：
#    scripts/with-isolated-docker.sh docker compose exec airflow airflow dags trigger rebas_release_sync

# 4. 全部綠燈後（約 3 分鐘）
curl 'localhost:8090/leaderboards/batting?season=2026'
open http://localhost:8090/docs   # OpenAPI 文件
```

- 對外 port 都只綁 `127.0.0.1`：API `8090`（容器內 `8080`，Cloud Run 慣例）、Airflow UI `8091`、PostgreSQL `5434`。被占用時用 `API_PORT`、`AIRFLOW_UI_PORT` 覆寫
- 可選：設 `GITHUB_TOKEN` 提高 GitHub API 的速率上限
- **資料還沒載入時，API 回 503 `DATA_NOT_READY`**：schema 由 DAG 的 `diff_against_ingested` 套用，API 不負責 migration。schema 建好之後、載入完成之前回 200 但資料是空的（`/seasons` 回空陣列，指定季別的查詢回 400 不存在的球季）
- 再觸發一次 DAG 時，沒有新 asset 就在 `diff_against_ingested` 結束，下載、載入、重算統計全部跳過（約 2 秒）

**從空資料庫跑一次的實測**（2026-12-12，本機 Docker，映像已 build 過）

| 項目 | 結果 |
|---|---|
| `make up` 到三個服務都 healthy | 16 秒 |
| Airflow 能列出 DAG | 再約 10 秒 |
| 全量載入（16 個 asset、1,417 場、拒收 0 場） | 2 分 43 秒（`list_releases` 3 秒、`ingest_asset` × 16 共 2 分 35 秒、`refresh_stats` 3 秒） |
| 再跑一次（沒有新資料） | 2.2 秒，`ingest_asset` 與 `refresh_stats` 都是 skipped |
| 記下的資料品質問題 | 1,923 筆（見下方） |

### 測試

```bash
make db-up      # 只起 postgres（測試用 database cpbl_test）
make test-py    # pipeline：pytest，含 Airflow DagBag 匯入測試
make test-api   # api：vitest
```

兩組測試共用 `cpbl_test` 並各自重建 schema，**不要同時跑**。CI（`.github/workflows/ci.yml`）把兩組放在不同的 runner、各自有一個 `postgres:17` service container。和中職官方數字比對的測試（下一節）需要載滿資料的開發資料庫，標成 `slow`，預設與 CI 都不跑：

```bash
cd pipeline && uv run pytest -m slow tests/test_golden.py -v
```

## 進階數據的定義與驗證

### 權重不套 MLB 的，用中職當季資料自己推

wOBA 權重與 FIP 常數每季從中職當季的逐打席資料推導，不套 MLB 或 FanGraphs 的數字，因為兩個聯盟的得分環境不同（程式在 `pipeline/cpbl_pipeline/stats/run_values.py`）：

1. **得分期望值矩陣（RE）**：每種「出局數 × 壘包」狀態下，這個半局平均還會再得幾分。主隊第 9 局以後的半局排除，因為再見得分會讓半局提早結束
2. **每個打席的價值**：打席後狀態的 RE − 打席前狀態的 RE ＋ 這個打席得到的分
3. **線性權重**：每種事件（保送、觸身、一安、二安、三安、全壘打）的平均價值減掉出局的平均價值，再乘上一個縮放係數，讓聯盟 wOBA 等於聯盟上壘率
4. **FIP 常數**：讓聯盟整體 FIP 等於聯盟整體 ERA

```
wOBA = (wBB·(BB−IBB) + wHBP·HBP + w1B·1B + w2B·2B + w3B·3B + wHR·HR) / (AB + BB − IBB + SF + HBP)
FIP  = (13·HR + 3·(BB + HBP) − 2·K) / IP + FIP 常數
```

每個公式都有手算得出答案的單元測試（`pipeline/tests/test_run_values.py`）。例如 FIP 常數的 fixture：18 局、自責 8 分、全壘打 2、保送 6、觸身 1、三振 12 → 聯盟 ERA 4，常數 = 4 − (13×2 + 3×7 − 2×12)/18 = 49/18 ≈ 2.722。

**推導結果**

| 季 | wBB | wHBP | w1B | w2B | w3B | wHR | 縮放 | 聯盟 wOBA | FIP 常數 | RE(0 出局, 空壘) |
|---|---|---|---|---|---|---|---|---|---|---|
| 2023 | 0.755 | 0.779 | 0.944 | 1.375 | 1.592 | 2.182 | 1.257 | 0.329 | 3.122 | 0.473 |
| 2024 | 0.752 | 0.797 | 0.955 | 1.325 | 1.799 | 2.144 | 1.240 | 0.330 | 3.247 | 0.472 |
| 2025 | 0.721 | 0.732 | 0.921 | 1.425 | 1.763 | 2.308 | 1.320 | 0.320 | 2.997 | 0.453 |
| 2026 | 0.764 | 0.787 | 0.952 | 1.379 | 1.979 | 2.295 | 1.356 | 0.319 | 2.869 | 0.420 |

和 MLB 的量級（wBB 約 0.7、wHR 約 2.0、FIP 常數 3.1–3.2、RE(0,0) 約 0.5）一致。中職得分環境略低，所以 RE(0,0) 與 FIP 常數稍小。

**2026 得分期望值矩陣**（列：出局數；欄：壘包，一壘 +1、二壘 +2、三壘 +4）

| 出局 \ 壘包 | 0 空 | 1 一 | 2 二 | 3 一二 | 4 三 | 5 一三 | 6 二三 | 7 滿 |
|---|---|---|---|---|---|---|---|---|
| 0 | 0.420 | 0.772 | 1.043 | 1.369 | 1.373 | 1.635 | 2.127 | 2.403 |
| 1 | 0.218 | 0.445 | 0.647 | 0.847 | 1.009 | 1.207 | 1.221 | 1.547 |
| 2 | 0.076 | 0.172 | 0.297 | 0.411 | 0.365 | 0.393 | 0.590 | 0.724 |

### 和中職官方數字比對

正確性的基準是中職官網「全記錄查詢」的 2026 年例行賽數字。一次性腳本（`scripts/fetch_golden.py`，用 Playwright 開正常頁面，不進 DAG、不在 CI 跑）把官方預設列表（達規定打席／投球局數的球員）存成 `pipeline/tests/golden/cpbl_2026_regular.json`，slow 測試逐項比對。

- 23 位達規定打者、13 位達規定投手全部以「姓名＋球隊」對上（兩邊的球員 ID 不同）
- 我們的數值四捨五入到官方顯示的位數後要完全相等；FIP 容許 ±0.010

| 項目 | 打者 | 投手 |
|---|---|---|
| AVG／OBP／SLG | 22/23 | — |
| ERA | — | 12/13 |
| WHIP | — | 12/13 |
| K% | 23/23 | 13/13 |
| BB% | 23/23（定義對齊前 12/23） | 13/13 |
| BABIP | 22/23 | 9/13 |
| FIP（±0.010） | — | 13/13 |

**剩下的差異都追到資料，不是公式**：這幾位球員的比賽在 Rebas 的 box score 與逐打席紀錄之間沒有任何對帳問題，差的是 Rebas 紀錄與官方紀錄。例如一位打者 Rebas 記 96 支安打、官方 97 支；一位投手 Rebas 記自責分 40、官方 39。另外 3 位投手的 BABIP，安打、全壘打、三振、保送、面對打者數都一樣，但官方數值隱含的分母比我們少 1–2，官方沒有公開投手的打數與高飛犧牲打，無法再往下追。每一筆差異都寫在測試的 `KNOWN_DIFFERENCES` 裡、附上證據；某一筆哪天不再有差異，測試會失敗，清單不會過期。

**差異只解釋、不調參數去湊**。權重與常數都由聯盟資料推出來，不為了對上官方去調。

**wOBA 沒有官方數值可比**：中職進階數據站只公布百分位排名，沒有原始數值。wOBA 的正確性由三件事支撐：手算的單元測試、聯盟加權平均剛好等於推導用的聯盟 wOBA、我們逐打席算的 RE24 和上游提供的 RE24 相關係數 0.991–0.994（2023–2026 每季 2.3–2.7 萬個打席）。

### 載入與計算時做的幾個決定

- **BB% 的定義跟中職官方一致**：打者 `BB% = (BB − IBB) / PA`，投手 `BB% = BB / BF`（含故意四壞）。官網的打者表與投手表本來就用不同定義：一位 2026 年 47 次四壞、其中 4 次故意、378 打席的打者，官方 BB% 是 11.38 = 43/378。改成這個定義後打者從 12/23 變成 23/23；投手如果也扣掉故意四壞，反而只剩 10/13。注意這和 FanGraphs 的 BB%（含故意四壞）不同
- **結果代碼 `''` 不算打席、`SH_FC` 不算打數**：上游文件沒列這兩個代碼。第一次全量載入後，打者 box 對帳不一致有 1,005 筆，其中 917 筆是打席數、全部是「我們多算」。追下去發現 `''` 大多是跑者被牽制或盜壘失敗結束半局、打者沒打完的打席，棒球規則不算打席；`SH_FC` 是犧牲觸擊、守備選擇抓前位跑者，不論怎麼處理都不算打數。修正後打者不一致降到 21 筆
- **全壘打後的壘包一律當成空的**：上游 2023–2026 的 1,373 支全壘打，「打席後壘包」全部記成一壘有人；其中 1,357 支同一半局還有下一個打席，那個打席開始時壘包全部是空的。照原值算會讓 wHR 多約 0.28（2026 年 2.58 → 2.30）。修正只放在計算層，資料庫保留上游原值，日後上游修正或有人拿資料比對時不會混淆
- **資料不一致記錄並繼續**：見上面「資料的限制」
- **一場比賽一個 transaction**：寫入函式要求呼叫時連線上沒有未 commit 的工作，否則直接報錯，不會順手幫呼叫端 commit。早期版本會偷偷 commit，同步中途掛掉時 asset 會被誤判成已載入、剩下的比賽永遠不會重試。同一場比賽出現在多個 release 時，以發布時間較新的為準，跟執行順序無關

**目前記下的資料品質問題**（從空資料庫全量載入後）

| 類型（`issue_type`） | 筆數 | 說明 |
|---|---|---|
| `unknown_pitch_type` | 1,077 | 全部是 2026 年的 `SW`，上游文件沒列 |
| `unknown_result_code` | 776 | `''`、`SH_E`、`SH_FC`、`SF_E`、`GIDP_E` 等文件外代碼 |
| `invalid_velocity` | 35 | 球速是亂碼或不在 50–170 km/h，存成 NULL |
| `batter_box_mismatch` | 21 | 逐打席加總和 box score 對不上 |
| `score_mismatch` | 7 | |
| `pitcher_box_mismatch` | 5 | |
| `duplicate_box_row` | 2 | 同一位投手在 box 出現兩次 |

## 部署到 GCP

本專案沒有實際部署（Cloud Composer 的月費對作品集不划算），以下是對照方案。API 的容器已經符合 Cloud Run 的要求：聽 `PORT` 環境變數（預設 8080）、非 root 使用者、多階段 build 只帶正式依賴，可以直接部署。

| 本機 | GCP | 要改的地方 |
|---|---|---|
| Airflow standalone 單一容器（LocalExecutor） | **方案 A：Cloud Composer 3**（託管 Airflow） | DAG 與 `cpbl_pipeline` 套件放進 Composer 的 bucket 或用 PyPI 套件安裝；`cpbl_db` 連線改存 Secret Manager。最省事，但月費數百美元起，就算一天只跑一次 DAG |
| | **方案 B：Compute Engine 小型 VM 自架** | 沿用同一份 compose 與映像，月費約數十美元。代價是升級、備份、監控都要自己來；standalone 官方定位是開發用，正式環境應拆成 api-server／scheduler／dag-processor |
| PostgreSQL 17 容器 | **Cloud SQL for PostgreSQL 17** | 開自動備份；API 用另一個只有 `SELECT` 權限的帳號；Cloud Run 透過 Cloud SQL connector 連線 |
| Fastify API 容器 | **Cloud Run** | 現有映像直接部署；`DATABASE_URL` 由 Secret Manager 注入；可以縮到 0，閒置時不收運算費 |
| 下載 asset 到暫存目錄 | **Cloud Storage** | 改成先存到 bucket 再讀，保留每次載入的原始檔，重跑時不必重新下載 |
| `.env`／compose 環境變數 | **Secret Manager** | `GITHUB_TOKEN`、資料庫密碼 |

## 專案結構

```
.
├── docker-compose.yml          # postgres、airflow、api
├── Makefile                    # up、db-up、test-py、test-api、golden
├── scripts/
│   ├── with-isolated-docker.sh # 隔離 DOCKER_CONFIG，所有 docker 指令都經過它
│   └── fetch_golden.py         # 一次性：抓中職官方 2026 數字
├── docker/postgres-init.sql    # 建 cpbl、cpbl_test、airflow 三個 database
├── db/migrations/              # 純 SQL migration，Python 與 Node 共用
├── pipeline/
│   ├── Dockerfile              # apache/airflow:3.4.0-python3.12 ＋ cpbl_pipeline
│   ├── dags/rebas_release_sync.py
│   ├── cpbl_pipeline/          # 不 import Airflow 的邏輯
│   │   ├── releases.py         # 列出 release 的 .zip asset、判斷比賽種類
│   │   ├── fetch.py            # 下載、SHA-256、只從記憶體讀 zip 內的單場 JSON
│   │   ├── parse.py            # 結構驗證
│   │   ├── players.py          # 姓名對回球員 ID
│   │   ├── reconcile.py        # 逐打席加總對 box score
│   │   ├── load.py             # 單場取代式寫入（一場一個 transaction）
│   │   ├── sync.py             # 決定哪些 asset 要處理，串起上面各步
│   │   └── stats/              # RE、線性權重、FIP 常數、季統計、九宮格
│   └── tests/                  # pytest；golden/ 是官方數字
├── api/
│   ├── Dockerfile              # 多階段 build，Cloud Run 可直接部署
│   ├── src/routes/             # seasons、leaderboards、players、games、data-quality
│   └── test/                   # vitest
└── .github/workflows/ci.yml
```

**API 端點**（完整參數與回應格式見 `http://localhost:8090/docs`）

| 端點 | 用途 |
|---|---|
| `GET /seasons` | 有哪些季、各種比賽各幾場 |
| `GET /leaderboards/batting`、`/leaderboards/pitching` | 排行榜；`sort` 白名單、`minPA`／`minIP` 預設為規定打席／投球局數 |
| `GET /players/:playerId` | 球員季成績與曾用名 |
| `GET /players/:playerId/arsenal` | 投手各球種的使用率、均速／最高速、揮空率 |
| `GET /players/:playerId/zones` | 進壘位置分布（好球帶九宮格＋四個壞球區）與揮空 |
| `GET /games`、`/games/:gameId` | 比賽列表；單場的 box score、逐打席與逐球 |
| `GET /data-quality` | 載入時記下的資料品質問題 |

查詢參數錯誤（不存在的球季、`sort` 不在白名單、`minPA` 負數、未知參數）一律回 400 與 `{ "error": { "code", "message" } }`，不會變成 500 或 SQL 錯誤。
