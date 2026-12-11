# Bug 紀錄

開發與資料驗證過程中發現的問題與解法記錄於此。

格式：症狀 → 原因 → 解法 → 怎麼發現的。「上游」指 Rebas Open Data 本身的資料問題，「本專案」指我們的程式。

---

## 2026-12-11 上游：全壘打的「打席後壘包」全部記成一壘有人

- **症狀**：算出來的全壘打線性權重偏高（2026 年 wHR 2.58，修正後約 2.30）
- **原因**：2023–2026 共 1,373 支全壘打的 `endBases` 都是 1（一壘有人）；同一半局緊接的下一個打席，開始時壘包全部是 0。全壘打後壘包一定是空的
- **解法**：計算 run value 時把全壘打類結果的結束壘包當 0；資料庫保留上游原值不改寫（見 decisions）
- **怎麼發現**：Task 10 真資料檢查時，wHR 比 MLB 量級（約 2.0）高出一截，回頭比對「這個打席結束」與「下一個打席開始」的壘包狀態

## 2026-12-11 本專案：結果代碼 `''` 與 `SH_FC` 歸類錯，對帳警告每場 2.3 筆

- **症狀**：第一次全量載入後，打者 box 對帳不一致 1,005 筆、投手 885 筆
- **原因**：計畫的對照表把 `''`（跑者出局結束半局、打者沒打完）算成打席，把 `SH_FC`（犧牲觸擊）算成打數；box 兩者都不算
- **解法**：改對照表（`constants.RESULT_COUNTING`），投手 BF 改用同一條「算不算打席」規則。打者不一致降到 21 筆
- **怎麼發現**：不一致集中在 PA 欄位、方向一致（我們多算），再看那些打席的出局數

## 2026-12-11 上游：同一位投手在 box score 出現兩次，整批載入中斷

- **症狀**：全量載入在 2024 年第 273 場崩潰，`UniqueViolation pitching_box_pkey`
- **原因**：上游 2024 G273（以及 2025 G105）主隊投手 box 有一列完全重複
- **解法**：數字完全相同就丟掉重複的那列並記 `duplicate_box_row` 警告；數字不同就把計數欄位加總（避免真實數據遺失）
- **怎麼發現**：真資料冒煙測試

## 2026-12-11 上游：球速欄位有亂碼，16 場比賽被整場拒收

- **症狀**：16 場被記成結構錯誤拒收
- **原因**：`velocity` 出現 `' '`、`'137a'`、`'12+'` 之類無法轉成數字的值
- **解法**：球速轉不成數字時存 NULL、記 `invalid_velocity` 警告，比賽照常載入（符合「資料不一致記錄並繼續」）
- **怎麼發現**：真資料冒煙測試

## 2026-12-11 本專案：重載已存在的比賽每場要 3.5 秒

- **症狀**：第一次全量同步花 38 分鐘
- **原因**：子表（打席、逐球、事件、跑者）的外鍵欄位沒有索引，`ON DELETE CASCADE` 刪舊比賽時每張子表都整張掃描
- **解法**：migration `0003_child_fk_indexes.sql`。全量同步降到約 3.5 分鐘
- **怎麼發現**：冒煙測試時注意到 2025 年資料（出現在兩個 release）重載特別慢

## 2026-12-11 本專案（審查時抓到）：寫入函式偷偷 commit 呼叫端的交易

- **症狀**：沒有實際發生；若照原寫法，同步中途失敗時 asset 會被誤判成已載入，剩下的比賽永遠不會重試
- **原因**：`load_game` 一開始先 `conn.commit()`，會把呼叫端還沒 commit 的「asset 開始處理」紀錄一起送出
- **解法**：改成要求連線必須是乾淨的，否則直接報錯（decisions D9）
- **怎麼發現**：Task 7 的 code review

## 2026-12-11 上游：球速出現 451、1441 這類不可能的數字，球種有空字串

- **症狀**：球種統計表的最高球速出現 451 km/h（2026 年四縫線速球），另有 256 球的球種是空字串、被當成一個獨立球種
- **原因**：上游有 21 球的球速能轉成數字但明顯打錯（13 球超過 165，最高 1441）；球種欄位空字串代表沒記錄
- **解法**：解析時球速超出 50–170 km/h 存 NULL、記 `invalid_velocity`（`reason: out_of_range`）；球種空字串存 NULL、不記警告。重載後球速範圍 63–168
- **怎麼發現**：Task 11 真資料檢查，看各球種最高球速

## 2026-12-11 本專案（審查時抓到）：季後賽排行榜一律回 500

- **症狀**：`GET /leaderboards/batting?season=2026&kind=challenge` 沒帶任何怪參數也回 500；使用者傳 `minPA=0.5`、`minIP=10.1` 也是 500
- **原因**：規定打席＝球隊出賽數 × 3.1，存成小數（挑戰賽 3 場 → 9.3）。`pa`、`ip_outs` 是整數欄位，PostgreSQL 把查詢參數推斷成整數，收到 9.3 就報 `invalid input syntax for type integer`
- **解法**：比較前先無條件進位成整數（`pa >= ceil(minPA)`、`ip_outs >= ceil(minIP × 3 − 1e-9)`，epsilon 避免浮點誤差多算一個出局），放在一個有單元測試的小函式；門檻參數加上限
- **怎麼發現**：Task 14 code review 時直接打正在跑的 API 容器。測試沒抓到是因為 fixture 的出賽數剛好 30 場（× 3.1 = 93，是整數）——**測試資料挑「剛好整除」的數字會藏住這類錯誤**

## 2026-12-11 第三方行為：Ajv 把 "Infinity"、"1e309" 轉成無限大，而且跳過 minimum／maximum 檢查

- **症狀**：schema 已經寫了 `maximum: 10000`，`minPA=Infinity`、`season=Infinity`、`limit=1e309` 還是回 500
- **原因**：Fastify 用的 Ajv 8 在型別轉換時把這些字串變成 ±Infinity，之後的 minimum／maximum 只對有限數字生效，等於放行
- **解法**：在 app 加一個全域 `preHandler`，驗證之後檢查 query 與 path 參數，任何非有限數字一律回 400 `BAD_REQUEST`
- **怎麼發現**：修上一筆時，加了 `maximum` 的測試仍然是 500，直接呼叫 ajv 確認行為

## 2026-12-12 全套冒煙（Task 16）：耗時紀錄

從空的資料庫 volume 跑一次（另開 compose project `cpbl-smoke`，不動開發用資料庫；映像已 build 過）：

- `make up` 到 postgres、airflow、api 都 healthy：16 秒；Airflow 列得出 DAG：再約 10 秒
- 全量載入（scheduled run）：2 分 43 秒。`list_releases` 3 秒、`ingest_asset` × 16 共 2 分 35 秒、`refresh_stats` 3 秒；16 個 asset、1,417 場、拒收 0；19 個 task 全部 success
- 手動觸發的第二次：2.2 秒，`ingest_asset`、`refresh_stats` 都是 skipped（沒有新 asset）
- `GET /leaderboards/batting?season=2026` 回 23 位達規定打者；資料品質問題 1,923 筆（`invalid_velocity` 35 筆，比 Task 8 冒煙時的 14 筆多，是 Task 11 加了 50–170 km/h 範圍檢查）

## 2026-12-12 本專案（冒煙時發現）：DAG 第一次跑完之前，API 一律回 500

- **症狀**：`make up` 之後馬上打 `GET /seasons` 回 500，log 是 `relation "core.game" does not exist`
- **原因**：schema 只由 DAG 的 `diff_against_ingested` 套用（`migrate()`），API 不跑 migration；空資料庫在第一次 DAG 執行前沒有任何資料表。500 的回應本身是對的（不外流 SQL 細節），只是看起來像壞掉
- **解法**：先寫進 README（「第一次 DAG 跑完之前 API 會回 500」），程式沒改。要改的話可以讓 API 啟動時檢查 schema、回 503 並說明「尚未載入資料」，或在 compose 加一個只跑 migration 的一次性服務；這是設計變更，留給作者決定
- **後續**（同日，作者決定）：共用的 error handler 把 PostgreSQL 的 `42P01`（資料表不存在）與 `3F000`（schema 不存在）對應成 503 `DATA_NOT_READY`，訊息說明「資料尚未載入，請啟用 Airflow DAG」；其他資料庫錯誤仍是不透露細節的 500。README 同步改寫
- **怎麼發現**：Task 16 全套冒煙，等 Airflow 就緒時順手打了 API

## 2026-12-12 本專案（冒煙時發現）：啟用 DAG 時會自己排一次，手動觸發的那次變成空跑

- **症狀**：照計畫「啟用 → 觸發」做，Airflow 裡出現兩個 run：`scheduled__...` 做了全量載入，`manual__...` 排在後面，2 秒就結束、下游全部 skipped
- **原因**：DAG 是 `@daily`、`catchup=False`、`max_active_runs=1`。啟用時 Airflow 會立刻排「最近一個區間」的 scheduled run；手動觸發的 run 只能等它跑完，那時已經沒有待處理的 asset，被 short-circuit 跳過（D12 的設計，行為正確）
- **解法**：README 改成「啟用 DAG 就會開始全量載入，不需要再手動觸發」，手動觸發列為之後重跑用
- **怎麼發現**：Task 16 全套冒煙，查 `dag_run` 表時看到兩個 run
