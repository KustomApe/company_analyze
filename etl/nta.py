"""国税庁 法人番号公表サイト（https://www.houjin-bangou.nta.go.jp/）の取り込み。

- 全件データ: 毎月末時点のスナップショット（CSV・Unicode 全国 zip）
- 差分データ: 日次の新規・変更レコード（直近40営業日分を公開）

ファイル番号は毎月変わるので、ダウンロードページを毎回読んでフォームを送信する。
"""

from __future__ import annotations

import html
import http.cookiejar
import io
import re
import shutil
import time
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .config import DATA_DIR
from .db import connect, finish_run, start_run

BASE = "https://www.houjin-bangou.nta.go.jp"
TOKEN_FIELD = "jp.go.nta.houjin_bangou.framework.web.common.CNSFWTokenProcessor.request.token"
UA = "company-analyze-etl/0.1 (local development)"
RAW_DIR = DATA_DIR / "raw" / "nta"

# 法人番号 CSV（Unicode 版）の30列。仕様書「法人番号システム Web-API / 公表データ」の項目順。
COLUMNS = [
    "sequence_number", "corporate_number", "process", "correct", "update_date",
    "change_date", "name", "name_image_id", "kind", "prefecture_name",
    "city_name", "street_number", "address_image_id", "prefecture_code", "city_code",
    "post_code", "address_outside", "address_outside_image_id", "close_date", "close_cause",
    "successor_corporate_number", "change_cause", "assignment_date", "latest", "en_name",
    "en_prefecture_name", "en_city_name", "en_address_outside", "furigana", "hihyoji",
]


@dataclass
class RemoteFile:
    file_no: str
    label: str
    file_date: date | None = None


# ------------------------------------------------------------------
# ダウンロード
# ------------------------------------------------------------------
class _Client:
    def __init__(self) -> None:
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def get(self, path: str) -> str:
        req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
        with self.opener.open(req, timeout=60) as res:
            return res.read().decode("utf-8")

    def post_download(self, path: str, token: str, file_no: str, dest_dir: Path) -> Path:
        body = urllib.parse.urlencode(
            {TOKEN_FIELD: token, "event": "download", "selDlFileNo": file_no}
        ).encode()
        req = urllib.request.Request(
            BASE + path, data=body, headers={"User-Agent": UA, "Referer": BASE + path}
        )
        with self.opener.open(req, timeout=600) as res:
            disposition = res.headers.get("Content-Disposition", "")
            # 例: filename*=utf-8'jp'00_zenkoku_all_20261130.zip
            m = re.search(r"filename\*?=(?:[\w-]+'[\w-]*')?\"?([^\";]+)", disposition, re.I)
            if not m:
                raise RuntimeError(f"zip が返ってきませんでした (file_no={file_no}): {res.headers}")
            name = urllib.parse.unquote(m.group(1))
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / name
            tmp = dest.with_suffix(".part")
            with open(tmp, "wb") as f:
                shutil.copyfileobj(res, f, length=1 << 20)
            tmp.rename(dest)
            return dest


def _unicode_csv_section(page: str) -> str:
    """ページ中の「CSV形式・Unicode」セクションだけを切り出す。"""
    start = page.find('id="csv-unicode"')
    end = page.find('id="xml-unicode"', start)
    if start < 0 or end < 0:
        raise RuntimeError("ダウンロードページの構造が変わっています（CSV形式・Unicode が見つからない）")
    return page[start:end]


def _token(page: str) -> str:
    m = re.search(re.escape(TOKEN_FIELD) + r'"\s+value="([^"]+)"', page)
    if not m:
        raise RuntimeError("フォームのトークンが見つかりません")
    return m.group(1)


def _wareki_to_date(text: str) -> date | None:
    m = re.search(r"令和(\d+|元)年(\d+)月(\d+)日", text)
    if not m:
        return None
    year = 1 if m.group(1) == "元" else int(m.group(1))
    return date(2018 + year, int(m.group(2)), int(m.group(3)))


def list_full_files(client: _Client) -> tuple[str, list[RemoteFile]]:
    page = client.get("/download/zenken/")
    section = _unicode_csv_section(page)
    # セクション内の最初のリンクが「全国」、以降は都道府県別
    ids = re.findall(r"doDownload\((\d+)\)", section)
    if not ids:
        raise RuntimeError("全件データのリンクが見つかりません")
    return _token(page), [RemoteFile(ids[0], "全国")]


def list_diff_files(client: _Client) -> tuple[str, list[RemoteFile]]:
    page = client.get("/download/sabun/")
    section = _unicode_csv_section(page)
    files = []
    for row in re.findall(r"<tr.*?</tr>", section, re.S):
        ids = re.findall(r"doDownload\((\d+)\)", row)
        if not ids:
            continue
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", row)).split())
        files.append(RemoteFile(ids[0], text, _wareki_to_date(text)))
    return _token(page), files


def download_full() -> Path:
    client = _Client()
    token, files = list_full_files(client)
    target = next((f for f in files if f.label.startswith("全国")), files[0])
    print(f"全件データ（全国）をダウンロード中: file_no={target.file_no}")
    path = client.post_download("/download/zenken/index.html", token, target.file_no, RAW_DIR / "full")
    print(f"saved {path} ({path.stat().st_size / 1e6:.0f} MB)")
    return path


def download_diffs(since: date | None = None) -> list[Path]:
    client = _Client()
    _, files = list_diff_files(client)
    out_dir = RAW_DIR / "diff"
    paths = []
    for f in sorted(files, key=lambda f: f.file_date or date.min):
        if since and f.file_date and f.file_date < since:
            continue
        existing = list(out_dir.glob(f"*_{f.file_date:%Y%m%d}.zip")) if f.file_date else []
        if existing:
            paths.append(existing[0])
            continue
        # トークンは1回使うと失効するので、ファイルごとにページを読み直す
        token, _ = list_diff_files(client)
        path = client.post_download("/download/sabun/index.html", token, f.file_no, out_dir)
        print(f"saved {path.name}")
        paths.append(path)
        time.sleep(1)  # 公的サイトへの配慮
    return paths


# ------------------------------------------------------------------
# 取り込み
# ------------------------------------------------------------------
STAGING_DDL = (
    "create temp table stg_nta ("
    + ", ".join(f"{c} text" for c in COLUMNS)
    + ") on commit drop"
)

_D = "nullif({0}, '')::date"
SELECT_CORP = f"""
select distinct on (corporate_number)
    corporate_number,
    name,
    nullif(furigana, ''),
    nullif(en_name, ''),
    nullif(kind, ''),
    nullif(prefecture_code, ''),
    nullif(city_code, ''),
    nullif(prefecture_name, ''),
    nullif(city_name, ''),
    nullif(street_number, ''),
    nullif(post_code, ''),
    nullif(address_outside, ''),
    nullif(en_prefecture_name, ''),
    nullif(en_city_name, ''),
    nullif(en_address_outside, ''),
    {_D.format('close_date')},
    nullif(close_cause, ''),
    nullif(successor_corporate_number, ''),
    nullif(change_cause, ''),
    {_D.format('assignment_date')},
    {_D.format('update_date')},
    {_D.format('change_date')},
    process,
    hihyoji = '1',
    process = '99'
from stg_nta
where latest = '1'
order by corporate_number, sequence_number::bigint desc
"""

CORP_COLS = """corporate_number, name, name_kana, name_en, kind, prefecture_code, city_code,
    prefecture_name, city_name, street_number, post_code, address_outside,
    en_prefecture_name, en_city_name, en_address_outside, close_date, close_cause,
    successor_corporate_number, change_cause, assignment_date, update_date, change_date,
    last_process, excluded_from_search, is_deleted"""

UPSERT_SET = ", ".join(
    f"{c.strip()} = excluded.{c.strip()}" for c in CORP_COLS.split(",") if c.strip() != "corporate_number"
)


def _csv_members(zip_path: Path) -> list[str]:
    with zipfile.ZipFile(zip_path) as z:
        return [n for n in z.namelist() if n.lower().endswith(".csv")]


def _copy_zip_into_staging(cur, zip_path: Path) -> int:
    with zipfile.ZipFile(zip_path) as z:
        for member in _csv_members(zip_path):
            with z.open(member) as raw, cur.copy(
                "copy stg_nta from stdin with (format csv, encoding 'UTF8')"
            ) as cp:
                # 先頭の BOM を除去してから流し込む
                head = raw.read(3)
                cp.write(head[3:] if head == b"\xef\xbb\xbf" else head)
                while chunk := raw.read(1 << 20):
                    cp.write(chunk)
    return cur.execute("select count(*) from stg_nta").fetchone()[0]


def load_full(zip_path: Path, force: bool = False) -> None:
    """全件データで corporations を作り直す（既存行は上書き、無い行は追加）。"""
    m = re.search(r"(\d{8})", zip_path.name)
    file_date = date(int(m.group(1)[:4]), int(m.group(1)[4:6]), int(m.group(1)[6:])) if m else None
    with connect() as conn:
        run_id = start_run(conn, "nta_full", zip_path.name, file_date, force=force)
        if run_id is None:
            print(f"{zip_path.name} は取り込み済みです（--force で再取り込み）")
            return
        try:
            with conn.cursor() as cur:
                cur.execute(STAGING_DDL)
                t0 = time.time()
                n = _copy_zip_into_staging(cur, zip_path)
                print(f"staging に {n:,} 行を読み込み ({time.time() - t0:.0f}s)")
                # 大量投入中に GIN(trgm) 索引を1行ずつ更新すると非常に遅いので、
                # 主キー以外の索引をいったん外して最後に作り直す
                index_defs = [
                    r[0]
                    for r in cur.execute(
                        "select indexdef from pg_indexes where tablename = 'corporations' "
                        "and indexname <> 'corporations_pkey'"
                    )
                ]
                for (name,) in cur.execute(
                    "select indexname from pg_indexes where tablename = 'corporations' "
                    "and indexname <> 'corporations_pkey'"
                ).fetchall():
                    cur.execute(f'drop index "{name}"')
                t0 = time.time()
                cur.execute(
                    f"insert into corporations ({CORP_COLS}) {SELECT_CORP} "
                    f"on conflict (corporate_number) do update set {UPSERT_SET}, loaded_at = now()"
                )
                print(f"corporations へ {cur.rowcount:,} 行を upsert ({time.time() - t0:.0f}s)")
                t0 = time.time()
                cur.execute("set local maintenance_work_mem = '1GB'")
                for ddl in index_defs:
                    cur.execute(ddl)
                print(f"索引を再作成 ({time.time() - t0:.0f}s)")
            conn.commit()
            finish_run(conn, run_id, n)
        except Exception as e:
            conn.rollback()
            finish_run(conn, run_id, 0, "failed", str(e)[:1000])
            raise
        conn.execute("analyze corporations")
        conn.commit()


CHANGE_INSERT = f"""
insert into corporation_changes (
    source_file, sequence_number, corporate_number, process, is_correction, update_date,
    change_date, name, name_kana, kind, prefecture_code, city_code, prefecture_name, city_name,
    street_number, post_code, address_outside, close_date, close_cause,
    successor_corporate_number, change_cause, is_latest)
select %s, sequence_number::bigint, corporate_number, process, correct = '1',
    {_D.format('update_date')}, {_D.format('change_date')}, name, nullif(furigana, ''),
    nullif(kind, ''), nullif(prefecture_code, ''), nullif(city_code, ''),
    nullif(prefecture_name, ''), nullif(city_name, ''), nullif(street_number, ''),
    nullif(post_code, ''), nullif(address_outside, ''), {_D.format('close_date')},
    nullif(close_cause, ''), nullif(successor_corporate_number, ''), nullif(change_cause, ''),
    latest = '1'
from stg_nta
on conflict (source_file, sequence_number) do nothing
"""


def load_diff(zip_path: Path) -> None:
    """差分データ1日分: 履歴に追記し、最新レコードで corporations を更新する。"""
    m = re.search(r"(\d{8})", zip_path.name)
    file_date = date(int(m.group(1)[:4]), int(m.group(1)[4:6]), int(m.group(1)[6:])) if m else None
    with connect() as conn:
        run_id = start_run(conn, "nta_diff", zip_path.name, file_date)
        if run_id is None:
            return
        try:
            with conn.cursor() as cur:
                cur.execute(STAGING_DDL)
                n = _copy_zip_into_staging(cur, zip_path)
                cur.execute(CHANGE_INSERT, (zip_path.name,))
                cur.execute(
                    f"insert into corporations ({CORP_COLS}) {SELECT_CORP} "
                    f"on conflict (corporate_number) do update set {UPSERT_SET}, loaded_at = now() "
                    f"where corporations.update_date is null or excluded.update_date >= corporations.update_date"
                )
                print(f"{zip_path.name}: {n:,} 件の変更、corporations {cur.rowcount:,} 行を更新")
            conn.commit()
            finish_run(conn, run_id, n)
        except Exception as e:
            conn.rollback()
            finish_run(conn, run_id, 0, "failed", str(e)[:1000])
            raise


def latest_full_zip() -> Path | None:
    files = sorted((RAW_DIR / "full").glob("*.zip"))
    return files[-1] if files else None


def sync_diffs() -> None:
    """全件データの日付以降の差分をダウンロードして順に適用する。"""
    with connect() as conn:
        row = conn.execute(
            "select max(file_date) from ingest_runs where source in ('nta_full','nta_diff') and status='done'"
        ).fetchone()
    since = row[0]
    if since is None:
        raise SystemExit("先に全件データを取り込んでください: uv run etl nta full")
    paths = download_diffs(since=since)
    for p in sorted(paths):
        load_diff(p)
