"""EDINET コードリスト（金融庁）の取り込み。API キー不要。

https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip
CSV（CP932）: 1行目に基準日と件数、2行目がヘッダ。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .config import DATA_DIR
from .db import connect, finish_run, start_run
from .http import UA, download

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


# ------------------------------------------------------------------
# EDINET API v2（要 .env の EDINET_API_KEY）
# ------------------------------------------------------------------
API_BASE = "https://api.edinet-fsa.go.jp/api/v2"
API_PAUSE = 1.0  # リクエスト間隔（秒）

DOC_COLUMNS = [
    "doc_id", "edinet_code", "sec_code", "corporate_number", "filer_name", "fund_code",
    "ordinance_code", "form_code", "doc_type_code", "period_start", "period_end", "submitted_at",
    "description", "issuer_edinet_code", "subject_edinet_code", "subsidiary_edinet_code",
    "current_report_reason", "parent_doc_id", "withdrawal_status", "doc_info_edit_status",
    "disclosure_status", "has_xbrl", "has_pdf", "has_csv", "legal_status", "list_date",
]

# 残すテキストブロック（それ以外の長文 HTML は捨てる）
TEXT_BLOCKS = {
    "jpcrp_cor:OverviewOfAffiliatedEntitiesTextBlock",        # 関係会社の状況
    "jpcrp_cor:CompanyHistoryTextBlock",                       # 沿革
    "jpcrp_cor:DescriptionOfBusinessTextBlock",                # 事業の内容
    "jpcrp_cor:MajorShareholdersTextBlock",                    # 大株主の状況
    "jpcrp_cor:InformationAboutEmployeesTextBlock",            # 従業員の状況
    "jpcrp_cor:InformationAboutOfficersTextBlock",             # 役員の状況
    "jpcrp_cor:CareerSummaryInformationAboutDirectorsAndCorporateAuditorsTextBlock",  # 役員の略歴
}


def _api_key() -> str:
    key = os.environ.get("EDINET_API_KEY", "").strip()
    if not key:
        raise SystemExit(".env に EDINET_API_KEY を設定してください")
    return key


def _api_get(path: str, params: dict, retries: int = 3) -> tuple[str, bytes]:
    query = urllib.parse.urlencode({**params, "Subscription-Key": _api_key()})
    req = urllib.request.Request(f"{API_BASE}{path}?{query}", headers={"User-Agent": UA})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=180) as res:
                body = res.read()
                time.sleep(API_PAUSE)
                return res.headers.get("Content-Type", ""), body
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == retries - 1:
                # キーが URL に含まれるので、例外メッセージにはパスだけを出す
                raise RuntimeError(f"EDINET API エラー: {path} {type(e).__name__}: {getattr(e, 'code', '')}") from None
            time.sleep(5 * (attempt + 1))
    raise AssertionError


def _doc_row(r: dict, list_date: date) -> tuple:
    def d(v):
        return v[:10] if v else None
    return (
        r["docID"], r.get("edinetCode"), r.get("secCode"),
        r["JCN"] if r.get("JCN") and re.fullmatch(r"\d{13}", r["JCN"]) else None,
        r.get("filerName"), r.get("fundCode"), r.get("ordinanceCode"), r.get("formCode"),
        r.get("docTypeCode"), d(r.get("periodStart")), d(r.get("periodEnd")),
        r.get("submitDateTime"), r.get("docDescription"), r.get("issuerEdinetCode"),
        r.get("subjectEdinetCode"), r.get("subsidiaryEdinetCode"), r.get("currentReportReason"),
        r.get("parentDocID"), r.get("withdrawalStatus"), r.get("docInfoEditStatus"),
        r.get("disclosureStatus"), r.get("xbrlFlag") == "1", r.get("pdfFlag") == "1",
        r.get("csvFlag") == "1", r.get("legalStatus"), list_date,
    )


def sync_documents(since: date | None = None, until: date | None = None) -> None:
    """日ごとの提出書類一覧を取得して edinet_documents に upsert する。

    since 省略時: 前回取得した最終日の前日から（初回は365日前から）。
    """
    until = until or date.today()
    with connect() as conn:
        if since is None:
            last = conn.execute(
                "select max(file_date) from ingest_runs where source='edinet_docs' and status='done'"
            ).fetchone()[0]
            since = (last - timedelta(days=1)) if last else until - timedelta(days=365)
        cols = ", ".join(DOC_COLUMNS)
        updates = ", ".join(f"{c} = excluded.{c}" for c in DOC_COLUMNS if c != "doc_id")
        day = since
        total = 0
        while day <= until:
            _, body = _api_get("/documents.json", {"date": day.isoformat(), "type": 2})
            payload = json.loads(body)
            status = str(payload.get("metadata", {}).get("status") or payload.get("StatusCode"))
            if status != "200":
                raise RuntimeError(f"documents.json {day}: {payload.get('metadata') or payload}")
            rows = [_doc_row(r, day) for r in payload.get("results", []) if r.get("docID")]
            run_id = start_run(conn, "edinet_docs", day.isoformat(), day, force=True)
            with conn.cursor() as cur:
                cur.execute("create temp table stg_docs (like edinet_documents including defaults) on commit drop")
                with cur.copy(f"copy stg_docs ({cols}) from stdin") as cp:
                    for row in rows:
                        cp.write_row(row)
                cur.execute(
                    # 同じ日の一覧に同じ書類が複数回載ることがある（後ろの方を採用）
                    f"insert into edinet_documents ({cols}) select distinct on (doc_id) {cols} from stg_docs "
                    f"order by doc_id, ctid desc "
                    f"on conflict (doc_id) do update set {updates}, loaded_at = now()"
                )
            conn.commit()
            finish_run(conn, run_id, len(rows))
            total += len(rows)
            if day.day == 1 or day == until:
                print(f"{day}: 累計 {total:,} 件")
            day += timedelta(days=1)


def _parse_csv_zip(data: bytes) -> tuple[list[tuple], list[tuple], dict[str, str]]:
    """CSV 変換版 zip から (facts, text_blocks, labels) を作る。監査報告書（jpaud）は除く。"""
    facts, blocks, labels = [], [], {}
    seen_blocks = set()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            base = name.rsplit("/", 1)[-1]
            if not base.endswith(".csv") or base.startswith("jpaud"):
                continue
            text = z.read(name).decode("utf-16")
            reader = csv.reader(io.StringIO(text), delimiter="\t")
            next(reader, None)
            for r in reader:
                if len(r) < 9:
                    continue
                element, label, context, rel, cons, ptype, unit, _unit_label, value = r[:9]
                labels.setdefault(element, label)
                if element.endswith("TextBlock"):
                    key = (element, context)
                    if element in TEXT_BLOCKS and key not in seen_blocks:
                        seen_blocks.add(key)
                        blocks.append((element, context, value))
                    continue
                if value in ("", "－"):
                    continue
                num = None
                if unit not in ("", "－"):
                    try:
                        num = Decimal(value)
                    except InvalidOperation:
                        num = None
                facts.append((
                    element, context, rel or None, cons or None, ptype or None,
                    None if unit in ("", "－") else unit,
                    num, None if num is not None else value,
                ))
    return facts, blocks, labels


def load_document_facts(conn, doc_id: str) -> int:
    path = RAW_DIR / "csv" / f"{doc_id}.zip"
    if not path.exists():
        content_type, body = _api_get(f"/documents/{doc_id}", {"type": 5})
        if "json" in content_type:
            raise RuntimeError(f"{doc_id}: CSV がありません {body[:200]!r}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    facts, blocks, labels = _parse_csv_zip(path.read_bytes())
    with conn.cursor() as cur:
        cur.execute("delete from edinet_facts where doc_id = %s", (doc_id,))
        cur.execute("delete from edinet_text_blocks where doc_id = %s", (doc_id,))
        cur.executemany(
            "insert into edinet_elements (element_id, label) values (%s, %s) on conflict do nothing",
            list(labels.items()),
        )
        with cur.copy(
            "copy edinet_facts (doc_id, element_id, context_id, relative_year, consolidation,"
            " period_type, unit, value_numeric, value_text) from stdin"
        ) as cp:
            for f in facts:
                cp.write_row((doc_id, *f))
        with cur.copy("copy edinet_text_blocks (doc_id, element_id, context_id, content) from stdin") as cp:
            for b in blocks:
                cp.write_row((doc_id, *b))
        # 主要指標はこの書類の分だけ計算して保存する
        cur.execute("delete from edinet_key_metrics where doc_id = %s", (doc_id,))
        cur.execute("insert into edinet_key_metrics select * from edinet_key_metrics_calc where doc_id = %s", (doc_id,))
    return len(facts)


def sync_facts(doc_types: list[str], since: date | None = None, limit: int | None = None) -> None:
    """一覧にある書類のうち、未取り込みの CSV をダウンロードして値を取り込む。"""
    with connect() as conn:
        docs = conn.execute(
            """
            select d.doc_id, d.filer_name, d.description from edinet_documents d
            where d.doc_type_code = any(%s) and d.ordinance_code = '010' and d.has_csv
              and d.withdrawal_status = '0'
              and (%s::date is null or d.submitted_at >= %s::date)
              and not exists (select 1 from ingest_runs r where r.source = 'edinet_facts'
                              and r.file_name = d.doc_id and r.status = 'done')
            order by d.submitted_at desc
            limit %s
            """,
            (doc_types, since, since, limit),
        ).fetchall()
        print(f"取り込み対象: {len(docs):,} 書類")
        ok = failed = 0
        for i, (doc_id, filer, desc) in enumerate(docs, 1):
            run_id = start_run(conn, "edinet_facts", doc_id)
            try:
                n = load_document_facts(conn, doc_id)
                conn.commit()
                finish_run(conn, run_id, n)
                ok += 1
            except Exception as e:
                conn.rollback()
                finish_run(conn, run_id, 0, "failed", str(e)[:1000])
                failed += 1
                print(f"  失敗 {doc_id} {filer}: {e}")
            if i % 50 == 0 or i == len(docs):
                print(f"  {i:,}/{len(docs):,} 完了（成功 {ok:,} / 失敗 {failed:,}）")
