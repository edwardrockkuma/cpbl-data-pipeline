[中文](README.md) | [English](README.en.md)

# cpbl-data-pipeline：中職逐球資料管線與進階數據 API

用 Airflow 把中華職棒 2023–2026 的公開逐球資料載進 PostgreSQL，以中職自己的聯盟環境推導 wOBA 權重與 FIP 常數，再由唯讀的 Fastify API 提供排行榜、球員、比賽與資料品質查詢。API 附 Swagger UI 與 OpenAPI 規格，可以直接在瀏覽器試打，前端也能從規格產生型別。

## 重點

- **可重跑、只做增量**：每個上游 asset 記下 SHA-256 與載入完成時間，DAG 每天跑一次，沒有新資料時比對完就結束（約 2 秒）。一場比賽一個 transaction，中途失敗重跑不會留下半套資料
- **權重從逐打席資料推導**：建得分期望值矩陣，每季推出 wOBA 權重與 FIP 常數。2026 年的 FIP 常數是 2.869，比常被直接套用的 MLB 值（3.1–3.2）低 0.2–0.3，照抄會讓每位投手的 FIP 都偏高
- **對照中職官方數字驗證**：23 位達規定打者、13 位達規定投手逐項比對，對不上的逐筆追到原因，連同證據寫進測試
- **資料品質問題記錄後照常載入**：上游是人工記錄，加總對不上、文件沒列出的代碼、無法解析的球速都寫進資料品質表，比賽照常載入。全量 1,417 場、拒收 0 場
- **測試與 CI**：公式都有手算得出答案的單元測試；pytest 與 vitest 在 GitHub Actions 上各自用一個 PostgreSQL service container 跑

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
- **`api/`（Node 24、TypeScript strict）**：Fastify 5 ＋ Kysely
- **`db/migrations/`**：純 SQL migration，Python 與 Node 共用同一份 schema 定義
- 本機用 Docker Compose 跑 postgres、airflow、api 三個服務

![Airflow DAG 執行畫面](docs/images/airflow-dag.png)

## 進階數據怎麼算

wOBA 權重與 FIP 常數每季從中職當季的逐打席資料推導，因為得分環境每個聯盟、每一季都不同（程式在 `pipeline/cpbl_pipeline/stats/run_values.py`）：

1. **得分期望值矩陣（RE）**：每種「出局數 × 壘包」狀態下，這個半局平均還會再得幾分。主隊第 9 局以後的半局排除，因為再見得分會讓半局提早結束
2. **每個打席的價值**：打席後狀態的 RE − 打席前狀態的 RE ＋ 這個打席得到的分
3. **線性權重**：每種事件（保送、觸身、一安、二安、三安、全壘打）的平均價值減掉出局的平均價值，再乘上一個縮放係數，讓聯盟 wOBA 等於聯盟上壘率
4. **FIP 常數**：讓聯盟整體 FIP 等於聯盟整體 ERA

```
wOBA = (wBB·(BB−IBB) + wHBP·HBP + w1B·1B + w2B·2B + w3B·3B + wHR·HR) / (AB + BB − IBB + SF + HBP)
FIP  = (13·HR + 3·(BB + HBP) − 2·K) / IP + FIP 常數
```

| 季 | wBB | wHBP | w1B | w2B | w3B | wHR | 縮放 | 聯盟 wOBA | FIP 常數 | RE(0 出局, 空壘) |
|---|---|---|---|---|---|---|---|---|---|---|
| 2023 | 0.755 | 0.779 | 0.944 | 1.375 | 1.592 | 2.182 | 1.257 | 0.329 | 3.122 | 0.473 |
| 2024 | 0.752 | 0.797 | 0.955 | 1.325 | 1.799 | 2.144 | 1.240 | 0.330 | 3.247 | 0.472 |
| 2025 | 0.721 | 0.732 | 0.921 | 1.425 | 1.763 | 2.308 | 1.320 | 0.320 | 2.997 | 0.453 |
| 2026 | 0.764 | 0.787 | 0.952 | 1.379 | 1.979 | 2.295 | 1.356 | 0.319 | 2.869 | 0.420 |

和 MLB 的量級（wBB 約 0.7、wHR 約 2.0、FIP 常數 3.1–3.2、RE(0,0) 約 0.5）一致。中職得分環境略低，所以 RE(0,0) 與 FIP 常數稍小。

## 怎麼驗證

正確性的基準是中職官網「全記錄查詢」的 2026 年例行賽數字。一次性腳本（`scripts/fetch_golden.py`，用 Playwright）把達規定打席／投球局數的球員存成本機的 JSON，測試逐項比對：數值四捨五入到官方顯示的位數後要完全相等，FIP 容許 ±0.010。官方數字不是本專案的資料，不適合轉散布，所以那份 JSON 不收進 repo，下表是 2026-12-11 抓取的數字的比對結果。

| 項目 | 打者 | 投手 |
|---|---|---|
| AVG／OBP／SLG | 22/23 | — |
| ERA | — | 12/13 |
| WHIP | — | 12/13 |
| K% | 23/23 | 13/13 |
| BB% | 23/23（定義對齊前 12/23） | 13/13 |
| BABIP | 22/23 | 9/13 |
| FIP（±0.010） | — | 13/13 |

- **對不上的都逐筆追過**：多數是 Rebas 紀錄和官方紀錄本身不同，例如一位打者 Rebas 記 96 支安打、官方 97 支。3 位投手的 BABIP 各項計數都一樣，但官方數值隱含的分母比我們少 1–2；官方沒公開投手的打數與高飛犧牲打，追不下去
- **差異清單不會過期**：每筆差異和證據寫在測試的 `KNOWN_DIFFERENCES` 裡；哪天某一筆不再有差異，測試會失敗
- **wOBA 沒有官方數值可比**（中職進階數據站只公布百分位排名），改由三件事支撐：手算的單元測試、聯盟加權平均剛好等於推導用的聯盟 wOBA、我們逐打席算的 RE24 和上游提供的 RE24 相關係數 0.991–0.994（2023–2026 每季 2.3–2.7 萬個打席）

## 資料上遇到的問題

- **全壘打後的壘包**：上游 1,373 支全壘打的「打席後壘包」（`endBases`）都是一壘有人，似乎與欄位定義（打席結束後的壘包狀況）有點出入：同一半局的下一個打席開始時，壘包都是空的。照原值計算，2026 年的 wHR 會多約 0.28。修正只放在計算層，資料庫保留上游原值
- **文件外的結果代碼**：`''`（跑者被牽制或盜壘失敗結束半局、打者沒打完）不算打席，`SH_FC`（犧牲觸擊、守備選擇抓前位跑者）不算打數。修正後，逐打席加總和 box score 對不上的打者從 1,005 筆降到 21 筆
- **BB% 的定義**：打者扣掉故意四壞、投手不扣，跟中職官網一致
- **寫入不替呼叫端 commit**：寫入函式要求連線上沒有未 commit 的工作，否則直接報錯。早期版本會順手 commit，同步中途掛掉時 asset 被誤判成已載入，剩下的比賽不再重試
- **同一場比賽出現在多個 release**：以發布時間較新的為準，跟執行順序無關

全量載入後共記下 1,923 筆資料品質問題（例如 2026 年上游文件沒列的球種 `SW`、無法解析或超出 50–170 km/h 的球速），可以用 `GET /data-quality` 查。

## 資料來源與授權

資料來自 [Rebas Open Data](https://github.com/rebas-tw/rebas.tw-open-data)（野球革命整理的中職公開逐球資料），以 ODC-By 1.0 授權。本專案的每個 API 回應都帶 `attribution` 欄位，內容是：

```
Data: Rebas Open Data (https://github.com/rebas-tw/rebas.tw-open-data), ODC-By 1.0
```

- **repo 不收錄任何原始資料檔**。管線執行時才從 GitHub Releases 下載；測試只用手寫的小 fixture。中職官網的成績也不收錄，只在測試註解與本文引用少數幾筆來說明差異
- **資料的限制**：上游資料是人工記錄的，進壘位置靠判讀轉播畫面，難免有少量偏差或筆誤。只有缺主鍵、型別錯這類結構錯誤才拒收該場，其他問題記錄後照常載入
- 本專案與野球革命沒有任何關係，也不代表其立場

## 本機啟動

需要 Docker（Compose v2）。docker 指令都經過 `scripts/with-isolated-docker.sh`，讓 Docker 不讀本機的 registry 憑證（這裡只用公開映像）。

```bash
# 1. 啟動 postgres、Airflow、API（第一次會 build 映像）
make up

# 2. Airflow UI：http://localhost:8091，帳號 admin，密碼在容器建立時自動產生：
scripts/with-isolated-docker.sh docker compose exec airflow \
  cat /opt/airflow/simple_auth_manager_passwords.json.generated

# 3. 啟用 DAG。啟用後 Airflow 會馬上排一次當天的執行，這一次就是全量載入
scripts/with-isolated-docker.sh docker compose exec airflow \
  airflow dags unpause rebas_release_sync

# 4. 全部綠燈後（約 3 分鐘）
curl 'localhost:8090/leaderboards/batting?season=2026'
open http://localhost:8090/docs   # OpenAPI 文件
```

對外 port 都只綁 `127.0.0.1`：API `8090`、Airflow UI `8091`、PostgreSQL `5434`。可調整的設定（`GITHUB_TOKEN`、port、資料庫連線）列在 `.env.example`，複製成 `.env` 後，`docker compose` 與 `make` 都會讀取；全部都有預設值，不設也能跑。

### 測試

```bash
make db-up      # 只起 postgres（測試用 database cpbl_test）
make test-py    # pipeline：pytest，含 Airflow DagBag 匯入測試
make test-api   # api：vitest
```

和官方數字比對的測試需要載滿資料的開發資料庫，以及自己抓的官方數字（repo 不附），標成 `slow`，預設與 CI 都不跑；沒有官方數字的檔案時會直接跳過：

```bash
(cd pipeline && uv run --group golden playwright install chromium)  # 第一次才需要
make golden   # 從中職官網抓一次，寫到 pipeline/tests/golden/（已 gitignore）
cd pipeline && uv run pytest -m slow tests/test_golden.py -v
```

## API 端點

互動式文件（Swagger UI）在 `http://localhost:8090/docs`，可以直接試打。機器可讀的 OpenAPI 規格在 `/docs/json`：前端可以用 openapi-typescript 之類的工具產生型別，AI coding agent 也能直接讀。規格、請求驗證、回應序列化共用同一份 JSON Schema，文件不會跟實際行為脫節。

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
│   └── tests/                  # pytest
├── api/
│   ├── Dockerfile              # 多階段 build、非 root
│   ├── src/routes/             # seasons、leaderboards、players、games、data-quality
│   └── test/                   # vitest
└── .github/workflows/ci.yml
```
