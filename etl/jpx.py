"""JPX（日本取引所グループ）の決算発表予定日を取り込む。

https://www.jpx.co.jp/listing/event-schedules/financial-announcement/index.html に、
「n 月に四半期末又は期末を迎えた決算発表予定会社の一覧」が Excel で公表される（月ごと。会社が予定日を決めるたびに更新）。
公表中の一覧しか置かれないので、取り込むたびに earnings_schedule に貯める。
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

import openpyxl

from .config import DATA_DIR
from .db import connect, finish_run, start_run
from .http import download, get_text

BASE = "https://www.jpx.co.jp"
PAGE = BASE + "/listing/event-schedules/financial-announcement/index.html"
RAW_DIR = DATA_DIR / "raw" / "jpx"
HEADER_KEYS = ("決算発表予定日", "コード", "会社名", "Issue Name", "決算期末", "業種名", "Industry", "種別")


def _date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    m = re.search(r"(\d{4})[/年.-](\d{1,2})[/月.-](\d{1,2})", str(v or ""))
    return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def parse(path: Path) -> tuple[date | None, list[tuple]]:
    """一覧の Excel → (現在の日付, [(コード, 決算期末, 種別, 予定日, 会社名, 業種, 市場区分)])。予定日が日付でない行（未定など）は除く。"""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    as_of, header, rows = None, None, []
    for r in ws.iter_rows(values_only=True):
        cells = [c for c in r if c is not None]
        if header is None:
            if cells and as_of is None and "現在" in str(cells[0]):
                as_of = _date(cells[0])
            if r and r[0] and str(r[0]).startswith("決算発表予定日"):
                header = [str(c or "").split("\n")[0].strip() for c in r]
                missing = [k for k in HEADER_KEYS if k not in header]
                if missing:
                    raise RuntimeError(f"{path.name}: JPX の一覧の列が変わっています（無い列: {missing}）")
            continue
        if not cells:
            continue
        row = dict(zip(header, r))
        d, fy = _date(row["決算発表予定日"]), _date(row["決算期末"])
        code = str(row["コード"] or "").strip()
        if not (d and fy and code):
            continue
        if isinstance(row["コード"], (int, float)):
            code = str(int(row["コード"]))
        rows.append((code, fy, str(row["種別"] or "").strip(), d, row["会社名"], row["業種名"], row.get("市場区分")))
    return as_of, rows


def file_urls() -> list[str]:
    html = get_text(PAGE)
    return sorted({BASE + h for h in re.findall(r'href="(/listing/event-schedules/financial-announcement/[^"]+\.xlsx?)"', html)})


UPSERT = """
insert into earnings_schedule (securities_code, fiscal_year_end, period, announce_date, name, industry,
                               market_segment, as_of, source_file)
values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
on conflict (securities_code, fiscal_year_end, period) do update set
    announce_date = excluded.announce_date, name = excluded.name, industry = excluded.industry,
    market_segment = excluded.market_segment, as_of = excluded.as_of, source_file = excluded.source_file,
    loaded_at = now()
where earnings_schedule.as_of is null or excluded.as_of >= earnings_schedule.as_of
"""


def sync() -> None:
    urls = file_urls()
    if not urls:
        raise RuntimeError(f"JPX のページに決算発表予定日の一覧が見つかりません: {PAGE}")
    total = 0
    with connect() as conn:
        for url in urls:
            path = download(url, RAW_DIR / url.rsplit("/", 1)[-1])
            run_id = start_run(conn, "jpx_earnings", path.name)
            if run_id is None:
                print(f"JPX 決算発表予定日 {path.name}: 取り込み済み")
                continue
            try:
                as_of, rows = parse(path)
                with conn.cursor() as cur:
                    cur.executemany(UPSERT, [(*r[:7], as_of, path.name) for r in rows])
                conn.commit()
                finish_run(conn, run_id, len(rows))
                total += len(rows)
                print(f"JPX 決算発表予定日 {path.name}（{as_of} 現在）: {len(rows):,} 件")
            except Exception as e:
                conn.rollback()
                finish_run(conn, run_id, 0, "failed", str(e)[:500])
                raise
    if total:
        print(f"JPX 決算発表予定日: 計 {total:,} 件を取り込みました")


def upcoming(conn, codes: list[str], since: date) -> dict[str, list[dict]]:
    """4 桁コード → since 以降の予定 [{date, period, fiscal_year_end}]（日付順）。"""
    rows = conn.execute(
        "select securities_code, announce_date, period, fiscal_year_end from earnings_schedule"
        " where securities_code = any(%s) and announce_date >= %s order by announce_date",
        (codes, since),
    ).fetchall()
    out: dict[str, list[dict]] = {c: [] for c in codes}
    for code, d, period, fy in rows:
        out[code].append({"date": d, "period": period, "fiscal_year_end": fy})
    return out
