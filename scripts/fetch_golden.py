"""Fetch the official CPBL 2026 regular-season figures once, as golden values.

One-off script (decision D6): not part of the DAG, not run in CI. Run it with
`make golden`, review the diff and commit the JSON it writes
(pipeline/tests/golden/cpbl_2026_regular.json); tests/test_golden.py compares
our stats.* tables with it.

Source: https://www.cpbl.com.tw/stats/recordall (全記錄查詢), read through the
normal page UI only: the dropdowns, the 查詢 button and the page links. No
internal API calls, no token handling. Headless Chromium in a fresh context,
3 seconds between page actions, no retries.

What the page looks like (checked by hand on 2026-12-11):
- Form selects: KindCode (A = 一軍例行賽), Year (2026), Position
  (01 = 野手成績, 02 = 投手成績), PageSize (15 / 30 / 45 / 60), and a 查詢
  button. The default list holds only qualified players (2026: 23 batters,
  13 pitchers), sorted by AVG / ERA.
- The table is div.RecordTable > table. The first cell of each row holds the
  team (logo link title) and the name (span.name; ▲ marks a non-active player).
- Batter columns: 排名 球員 打擊率 出賽數 打席 打數 得分 打點 安打 一安 二安 三安
  全壘打 壘打數 長打數 四壞 （故四） 死球 被三振 雙殺打 犧短 犧飛 盜壘 盜壘刺 上壘率
  長打率 整體攻擊指數 滾飛出局比 保送三振比 OPS+ K% BB% BABIP BIP%
- Pitcher columns: 排名 球員 防禦率 出賽數 先發 救援 完投 完封 勝場 敗場 救援成功
  中繼成功 打席 投球數 投球局數 被安打 被全壘打 失分 自責分 四壞 （故四） 死球 奪三振
  暴投 投手犯規 每局被上壘率 被打擊率 滾飛出局比 保送三振比 K9值 B9值 H9值 K% BB%
  BABIP FIP ERA+
- 四壞 includes intentional walks; （故四） is the IBB part. K% / BB% are
  percentages with two decimals.
- The advanced-stats site (stats.cpbl.com.tw) was also checked: its export is
  XLSX and holds only percentile ranks (PR 0-99) for wOBA / whiff%, no raw
  values, so it is not used and the golden set has no wOBA / whiff%.

Usage (from pipeline/): uv run --group golden python ../scripts/fetch_golden.py OUT.json
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import re
import sys
import time

from playwright.sync_api import Page, sync_playwright

from cpbl_pipeline.golden import (
    BATTER_COLUMNS,
    PITCHER_COLUMNS,
    RawRecordRow,
    assemble_record_rows,
    to_golden,
)

URL = "https://www.cpbl.com.tw/stats/recordall"
PAUSE_S = 3

# Runs in the page and returns raw text only; cpbl_pipeline.golden turns it
# into records, so that part is unit-tested without a browser. textContent
# (not innerText) keeps the text independent of CSS, as the page source has it.
# Data rows are the ones with a span.name; the header row has none.
_READ_TABLE_JS = """() => {
  const table = document.querySelector("div.RecordTable table");
  if (!table) return null;
  return {
    headers: [...table.querySelectorAll("th:not(.sticky)")].map(th => th.textContent),
    rows: [...table.querySelectorAll("tr")]
      .filter(tr => tr.querySelector("span.name"))
      .map(tr => ({
        team: tr.querySelector("td.sticky a[title]")?.getAttribute("title") ?? "",
        name: tr.querySelector("span.name").textContent,
        cells: [...tr.querySelectorAll("td:not(.sticky)")].map(td => td.textContent),
      })),
  };
}"""


class Blocked(RuntimeError):
    """The page is not the record table we expect (captcha, block, redesign)."""


def _pause() -> None:
    time.sleep(PAUSE_S)


def _read_table(page: Page) -> list[dict[str, str]]:
    """The record table currently on the page, one dict per player."""
    table = page.evaluate(_READ_TABLE_JS)
    if table is None:
        raise Blocked("no div.RecordTable table on the page")
    rows = [RawRecordRow(**row) for row in table["rows"]]
    return assemble_record_rows(table["headers"], rows)


def _query(page: Page, position: str, title: str) -> list[dict[str, str]]:
    """Pick 2026 / 一軍例行賽 / `position`, press 查詢 and read every page."""
    for selector, value in (
        ("select[name='KindCode']", "A"),
        ("select[name='Year']", "2026"),
        ("#Position", position),
    ):
        page.select_option(selector, value)
        _pause()
    if page.is_visible("#PageSize"):
        page.select_option("#PageSize", "60")
        _pause()
    page.click("input[type=button][value='查詢']")
    page.wait_for_load_state("networkidle")
    _pause()
    heading = page.inner_text(".DistTitle h3").strip()
    if heading != title:
        raise Blocked(f"expected the {title} table, page shows {heading!r}")

    rows = _read_table(page)
    # Further pages, if any, through the page's own 下一頁 link.
    while page.is_visible("#Pagination a.next"):
        page.click("#Pagination a.next")
        page.wait_for_load_state("networkidle")
        _pause()
        rows += _read_table(page)

    setting = page.query_selector("#Pagination .setting")
    if setting is not None:
        total = re.search(r"(\d+)\s*筆", setting.inner_text())
        if total and int(total.group(1)) != len(rows):
            raise RuntimeError(f"{title}: page says {total.group(1)} rows, read {len(rows)}")
    return rows


def fetch() -> dict:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_context(locale="zh-TW").new_page()
            response = page.goto(URL, wait_until="networkidle")
            _pause()
            if response is None or response.status != 200 or "全記錄查詢" not in page.title():
                raise Blocked(f"unexpected page: status {response and response.status}, {page.title()!r}")
            batter_rows = _query(page, "01", "野手成績")
            pitcher_rows = _query(page, "02", "投手成績")
        finally:
            browser.close()

    batters, batter_decimals = to_golden(batter_rows, BATTER_COLUMNS)
    pitchers, pitcher_decimals = to_golden(pitcher_rows, PITCHER_COLUMNS)
    return {
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "sources": [URL],
        "season": 2026,
        "kind": "regular",
        "notes": (
            "Official default list: qualified players only. k_pct / bb_pct are"
            " percentages as displayed; bb includes ibb; ip is the official 6.2"
            " notation and ip_outs the same in outs. decimals: places shown"
            " by the official table, used to round our values before comparing."
        ),
        "decimals": {"batters": batter_decimals, "pitchers": pitcher_decimals},
        "batters": batters,
        "pitchers": pitchers,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: fetch_golden.py OUT.json", file=sys.stderr)
        return 2
    golden = fetch()
    out = Path(argv[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(golden, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(golden['batters'])} batters, {len(golden['pitchers'])} pitchers -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
