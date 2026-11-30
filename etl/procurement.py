"""調達ポータル 落札実績オープンデータの取り込み。

https://www.p-portal.go.jp/pps-web-biz/UAB02/OAB0201
- 年別全件: successful_bid_record_info_all_YYYY.zip（当年分は日々更新される）
- 日次差分: successful_bid_record_info_diff_YYYYMMDD.zip

CSV（UTF-8 BOM 付き、ヘッダ無し）の8列:
調達案件番号, 調達案件名称, 落札決定日, 落札価格, 入札方式コード, 府省コード, 落札者名, 法人番号
"""

from __future__ import annotations

import re
import zipfile
from datetime import date
from pathlib import Path

from .config import DATA_DIR
from .db import connect, finish_run, start_run
from .http import download, get_text

LIST_URL = "https://www.p-portal.go.jp/pps-web-biz/UAB02/OAB0201"
FILE_URL = "https://api.p-portal.go.jp/pps-web-biz/UAB03/OAB0301?fileversion=v001&filename="
RAW_DIR = DATA_DIR / "raw" / "procurement"

STAGING_DDL = """
create temp table stg_award (
    case_id text, title text, award_date text, award_amount text,
    bid_method_code text, ministry_code text, winner_name text, corporate_number text
) on commit drop
"""

UPSERT = """
insert into procurement_awards (
    case_id, title, award_date, award_amount, bid_method_code, ministry_code,
    winner_name, corporate_number, source_file)
select distinct on (case_id, coalesce(cn, ''), winner_name)
    case_id, title, nullif(award_date, '')::date, nullif(award_amount, '')::numeric,
    nullif(bid_method_code, ''), nullif(ministry_code, ''), winner_name, cn, %s
from (
    select *, case when corporate_number ~ '^[0-9]{13}$' then corporate_number end as cn
    from stg_award
    where case_id <> '' and winner_name <> ''
) s
order by case_id, coalesce(cn, ''), winner_name, award_date desc
on conflict (case_id, coalesce(corporate_number, ''), winner_name) do update set
    title = excluded.title,
    award_date = excluded.award_date,
    award_amount = excluded.award_amount,
    bid_method_code = excluded.bid_method_code,
    ministry_code = excluded.ministry_code,
    source_file = excluded.source_file,
    loaded_at = now()
"""


def list_files() -> tuple[list[str], list[str]]:
    """(年別全件ファイル名, 日次差分ファイル名) を返す。"""
    page = get_text(LIST_URL)
    names = re.findall(r"doDownload\('([^']+\.zip)'\)", page)
    full = sorted({n for n in names if "_all_" in n})
    diff = sorted({n for n in names if "_diff_" in n})
    return full, diff


def load_file(zip_path: Path, force: bool = False) -> None:
    m = re.search(r"_(\d{8})\.zip$", zip_path.name)
    file_date = date(int(m[1][:4]), int(m[1][4:6]), int(m[1][6:])) if m else None
    source = "procurement_diff" if "_diff_" in zip_path.name else "procurement_full"
    with connect() as conn:
        run_id = start_run(conn, source, zip_path.name, file_date, force=force)
        if run_id is None:
            return
        try:
            with conn.cursor() as cur:
                cur.execute(STAGING_DDL)
                with zipfile.ZipFile(zip_path) as z:
                    for member in (n for n in z.namelist() if n.lower().endswith(".csv")):
                        with z.open(member) as raw, cur.copy(
                            "copy stg_award from stdin with (format csv, encoding 'UTF8')"
                        ) as cp:
                            head = raw.read(3)
                            cp.write(head[3:] if head == b"\xef\xbb\xbf" else head)
                            while chunk := raw.read(1 << 20):
                                cp.write(chunk)
                n = cur.execute("select count(*) from stg_award").fetchone()[0]
                cur.execute(UPSERT, (zip_path.name,))
                print(f"{zip_path.name}: {n:,} 行（upsert {cur.rowcount:,}）")
            conn.commit()
            finish_run(conn, run_id, n)
        except Exception as e:
            conn.rollback()
            finish_run(conn, run_id, 0, "failed", str(e)[:1000])
            raise


def sync_full() -> None:
    """年別全件をすべて取り込む。当年分は毎回取り直す。"""
    full, _ = list_files()
    this_year = str(date.today().year)
    for name in full:
        current = this_year in name
        path = download(FILE_URL + name, RAW_DIR / "full" / name, overwrite=current)
        load_file(path, force=current)


def sync_diff() -> None:
    """公開中の日次差分のうち、未取り込みのものを順に適用する。"""
    _, diff = list_files()
    for name in diff:
        path = download(FILE_URL + name, RAW_DIR / "diff" / name)
        load_file(path)
