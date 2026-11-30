"""EDINET コードリスト（金融庁）の取り込み。API キー不要。

https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip
CSV（CP932）: 1行目に基準日と件数、2行目がヘッダ。
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date

from .config import DATA_DIR
from .db import connect, finish_run, start_run
from .http import download

CODELIST_URL = "https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip"
RAW_DIR = DATA_DIR / "raw" / "edinet"

HEADER = [
    "ＥＤＩＮＥＴコード", "提出者種別", "上場区分", "連結の有無", "資本金", "決算日", "提出者名",
    "提出者名（英字）", "提出者名（ヨミ）", "所在地", "提出者業種", "証券コード", "提出者法人番号",
]


def _none(v: str) -> str | None:
    v = v.strip()
    return v or None


def sync_codelist() -> None:
    today = date.today()
    path = download(CODELIST_URL, RAW_DIR / f"Edinetcode_{today:%Y%m%d}.zip")
    with zipfile.ZipFile(path) as z:
        text = z.read(z.namelist()[0]).decode("cp932")
    reader = csv.reader(io.StringIO(text))
    meta = next(reader)
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", ",".join(meta))
    list_date = date(int(m[1]), int(m[2]), int(m[3])) if m else today
    header = next(reader)
    if header != HEADER:
        raise RuntimeError(f"EDINET コードリストの列が変わっています: {header}")

    rows = []
    for r in reader:
        if len(r) != len(HEADER):
            continue
        corp = r[12].strip()
        rows.append((
            r[0].strip(), _none(r[1]), _none(r[2]),
            {"有": True, "無": False}.get(r[3].strip()),
            float(r[4]) if r[4].strip() else None,
            _none(r[5]), _none(r[6]), _none(r[7]), _none(r[8]), _none(r[9]), _none(r[10]),
            _none(r[11]), corp if re.fullmatch(r"\d{13}", corp) else None, list_date,
        ))

    with connect() as conn:
        run_id = start_run(conn, "edinet_codelist", path.name, list_date, force=True)
        try:
            with conn.cursor() as cur:
                cur.execute("delete from edinet_filers")
                with cur.copy(
                    "copy edinet_filers (edinet_code, filer_type, listing_status, consolidated,"
                    " capital_million_yen, fiscal_year_end, name, name_en, name_kana, address,"
                    " industry, securities_code, corporate_number, list_date) from stdin"
                ) as cp:
                    for row in rows:
                        cp.write_row(row)
            conn.commit()
            finish_run(conn, run_id, len(rows))
            print(f"EDINET コードリスト（{list_date}）: {len(rows):,} 件")
        except Exception as e:
            conn.rollback()
            finish_run(conn, run_id, 0, "failed", str(e)[:1000])
            raise
