# 程式碼導覽（Reading Guide）

本文件依模組與資料流順序導覽 `cpbl-data-pipeline` 的設計與實作。

---

## 第 1 站：資料表

SQL migration 放在 `db/migrations/`，由 Python pipeline 與未來的 Node.js API 共用同一份 schema 定義（不使用 ORM 自動產生 migration，避免兩邊定義分歧）。

PostgreSQL 內部分成三層 schema：

- **`raw`**：管線執行紀錄與資料品質問題。
  - `raw.schema_migration`：記錄已套用的 `.sql` migration 檔名，確保 `migrate()` 冪等。
  - `raw.ingested_asset`：以 `(release_tag, asset_name)` 為唯一鍵，記錄已下載處理過的 GitHub Release asset、SHA-256 與場次統計。
  - `raw.data_quality_issue`：記錄結構錯誤（`error`）與對帳／代碼警告（`warning`），供 `/data-quality` 查詢（D4）。
- **`core`**：正規化後的比賽、球員、打席與逐球資料。
  - `core.game`：自然鍵 `(season, kind, seq)`，保留 `source_asset_id` 與 `source_published_at`，讓舊 release 不會覆蓋較新 release 的同一場比賽。
  - `core.player`、`core.player_name`：球員主檔與曾出現過的姓名歷史（因打席資料只有姓名、`playerId` 只在 box score）。
  - `core.batting_box`、`core.pitching_box`：對應上游 box score，欄位轉為 snake_case（`2B` → `doubles`、`3B` → `triples`），設定 `ON DELETE CASCADE` 方便單場取代式寫入。
  - `core.plate_appearance`、`core.pitch`、`core.pa_event`、`core.runner`：逐打席、逐球、非投球事件（SUB／BASE／NO_PITCH）與跑者異動，皆串聯 `ON DELETE CASCADE`。
- **`stats`**：衍生進階數據表與物化檢視（後續任務建立）。
