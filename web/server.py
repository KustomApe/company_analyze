"""企業情報検索のローカル Web アプリ（FastAPI）。

uv run web  →  http://127.0.0.1:8000
"""

from __future__ import annotations

import html
import os
import re
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row

from etl.config import DATABASE_URL

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="company-analyze")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

from .subsidies import router as subsidies_router  # noqa: E402
from .watchlist import router as watchlist_router  # noqa: E402
from .compare import router as compare_router  # noqa: E402

app.include_router(subsidies_router)
app.include_router(watchlist_router)
app.include_router(compare_router)


def _conn() -> psycopg.Connection:
    conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=True)
    conn.execute("set statement_timeout = '8s'")
    return conn


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


KANA = re.compile(r"^[ァ-ヶーぁ-ゖ\s　]+$")


def _to_katakana(s: str) -> str:
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s)


# ---------------------------------------------------------------
# 検索
# ---------------------------------------------------------------
SEARCH_SQL = """
select c.corporate_number, c.name, c.name_kana, k.label as kind_label,
       c.address, c.close_date, ef.securities_code, (ef.listing_status = '上場') as is_listed,
       ef.industry
from corporations c
left join code_corporation_kind k on k.code = c.kind
left join gbiz_basic gb on gb.corporate_number = c.corporate_number
left join lateral (
    select securities_code, listing_status, industry from edinet_filers e
    where e.corporate_number = c.corporate_number
    order by (e.listing_status = '上場') desc limit 1
) ef on true
where ({where})
  and (%(pref)s::text is null or c.prefecture_code = %(pref)s)
  and (%(include_closed)s or c.close_date is null)
  and (not %(listed)s or ef.listing_status = '上場')
order by (ef.listing_status = '上場') is true desc,
         (c.close_date is null) desc,
         (ef.listing_status is not null) desc,
         (c.name_normalized = %(norm)s) desc,
         (c.name_normalized like %(prefix)s) desc,
         gb.capital desc nulls last,
         length(c.name_normalized), c.name
limit %(limit)s offset %(offset)s
"""


@app.get("/api/search")
def search(
    q: str = Query("", max_length=100),
    pref: str | None = Query(None, pattern=r"^\d{2}$"),
    listed: bool = False,
    include_closed: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=5000),
):
    q = q.strip()
    if not q:
        return {"items": [], "total": 0}
    params = {"pref": pref, "listed": listed, "include_closed": include_closed,
              "limit": limit + 1, "offset": offset}
    digits = re.sub(r"[\s-]", "", q)
    with _conn() as conn:
        if re.fullmatch(r"\d{13}", digits):
            where = "c.corporate_number = %(cn)s"
            params["cn"] = digits
            params["norm"] = params["prefix"] = ""
        else:
            norm = conn.execute("select normalize_company_name(%s) as n", (q,)).fetchone()["n"]
            if not norm:
                return {"items": [], "total": 0}
            params["norm"] = norm
            params["prefix"] = _like_escape(norm) + "%"
            # 3文字以上は部分一致（trigram 索引が効く）、それ未満は前方一致
            params["pattern"] = ("%" + _like_escape(norm) + "%") if len(norm) >= 3 else params["prefix"]
            conds = ["c.name_normalized like %(pattern)s"]
            if KANA.match(q):
                kana = _to_katakana(re.sub(r"[\s　]", "", q))
                params["kana"] = ("%" + _like_escape(kana) + "%") if len(kana) >= 3 else _like_escape(kana) + "%"
                conds.append("c.name_kana like %(kana)s")
            if re.fullmatch(r"[0-9][0-9A-Za-z]{3}", q):  # 証券コード（4桁）
                params["sec"] = q.upper() + "0"
                conds.append("c.corporate_number in (select corporate_number from edinet_filers where securities_code = %(sec)s)")
            where = " or ".join(conds)
        rows = conn.execute(SEARCH_SQL.format(where=where), params).fetchall()
    has_more = len(rows) > limit
    return {"items": rows[:limit], "has_more": has_more, "offset": offset}


# ---------------------------------------------------------------
# 企業詳細
# ---------------------------------------------------------------
TEXT_LABELS = {
    "jpcrp_cor:DescriptionOfBusinessTextBlock": "事業の内容",
    "jpcrp_cor:CompanyHistoryTextBlock": "沿革",
    "jpcrp_cor:OverviewOfAffiliatedEntitiesTextBlock": "関係会社の状況",
    "jpcrp_cor:InformationAboutEmployeesTextBlock": "従業員の状況",
    "jpcrp_cor:MajorShareholdersTextBlock": "大株主の状況",
}


def _clean_text(s: str | None) -> str | None:
    if s is None:
        return None
    s = html.unescape(s)
    return re.sub(r"[ \t]+", " ", s).strip()


def _all(conn, sql, *args):
    return conn.execute(sql, args).fetchall()


def _one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


@app.get("/api/company/{cn}")
def company(cn: str):
    if not re.fullmatch(r"\d{13}", cn):
        raise HTTPException(400, "法人番号は13桁の数字です")
    with _conn() as conn:
        corp = _one(conn, """
            select c.*, k.label as kind_label, cc.label as close_cause_label
            from corporations c
            left join code_corporation_kind k on k.code = c.kind
            left join code_close_cause cc on cc.code = c.close_cause
            where c.corporate_number = %s""", cn)
        if corp is None:
            raise HTTPException(404, "法人が見つかりません")
        corp.pop("loaded_at", None)

        basic = _one(conn, "select * from gbiz_basic where corporate_number = %s", cn)
        insured = _one(conn, """
            select sum(insured_count) as insured_count, count(*) as office_count, max(last_fetched) as as_of
            from gbiz_offices where corporate_number = %s and closed_date is null""", cn)
        filers = _all(conn, "select * from edinet_filers where corporate_number = %s order by (listing_status = '上場') desc", cn)

        # EDINET: 最新の有価証券報告書と、その5期分の主要指標・役員・本文
        report = _one(conn, """
            select doc_id, doc_type_code, period_start, period_end, submitted_at, description
            from edinet_latest_annual_reports where corporate_number = %s""", cn)
        metrics, officers, texts = [], [], []
        if report:
            doc = report["doc_id"]
            metrics = _all(conn, """
                select * from edinet_key_metrics where doc_id = %s
                order by consolidated desc,
                         case period_key when 'CurrentYear' then 0 else substr(period_key, 6, 1)::int end desc""", doc)
            officers = _all(conn, """
                select o.name, o.title, o.date_of_birth, o.term_of_office, o.shares_held, t.content as career
                from edinet_officers o
                left join edinet_text_blocks t on t.doc_id = o.doc_id and t.context_id = o.context_id
                     and t.element_id = 'jpcrp_cor:CareerSummaryInformationAboutDirectorsAndCorporateAuditorsTextBlock'
                where o.doc_id = %s order by o.context_id""", doc)
            for o in officers:
                o["career"] = _clean_text(o["career"])
            blocks = _all(conn, "select element_id, content from edinet_text_blocks where doc_id = %s and element_id = any(%s)",
                          doc, list(TEXT_LABELS))
            by_el = {b["element_id"]: b["content"] for b in blocks}
            texts = [{"label": label, "content": _clean_text(by_el[el])} for el, label in TEXT_LABELS.items() if el in by_el]

        gbiz_fin = [] if metrics else _all(conn, """
            select fiscal_period, periods_ago, accounting_standard, net_sales, operating_revenue, ordinary_revenue,
                   ordinary_profit, net_income, capital, net_assets, total_assets, employee_count, major_shareholders
            from gbiz_financials where corporate_number = %s order by periods_ago nulls last""", cn)

        documents = _all(conn, """
            select d.doc_id, d.doc_type_code, t.label as doc_type_label, d.description, d.submitted_at, d.has_pdf
            from edinet_documents d left join code_edinet_doc_type t on t.code = d.doc_type_code
            where d.corporate_number = %s and d.withdrawal_status = '0'
            order by d.submitted_at desc limit 30""", cn)

        awards_sum = _one(conn, """
            select count(*) as count, sum(award_amount) as total, min(award_date) as first, max(award_date) as last
            from procurement_awards where corporate_number = %s""", cn)
        awards = _all(conn, """
            select case_id, title, award_date, award_amount, ministry_code from procurement_awards
            where corporate_number = %s order by award_date desc nulls last limit 30""", cn)

        def events(table, date_col, cols):
            total = _one(conn, f"select count(*) as n from {table} where corporate_number = %s", cn)["n"]
            rows = _all(conn, f"select {cols} from {table} where corporate_number = %s order by {date_col} desc nulls last limit 30", cn)
            return {"total": total, "items": rows}

        subsidies = events("gbiz_subsidies", "certified_date", "certified_date, title, amount, target, issuer")
        certifications = events("gbiz_certifications", "certified_date", "certified_date, title, target, category, issuer")
        commendations = events("gbiz_commendations", "certified_date", "certified_date, title, target, category, issuer")
        gbiz_procurements = events("gbiz_procurements", "order_date", "order_date, title, amount, ordering_org")
        patents_by_type = _all(conn, """
            select right_type, count(distinct coalesce(registration_number, id::text)) as n
            from gbiz_patents where corporate_number = %s group by 1 order by 2 desc""", cn)
        patents = _all(conn, """
            select * from (
                select distinct on (right_type, coalesce(registration_number, id::text))
                       right_type, registration_number, application_date, title, document_url
                from gbiz_patents where corporate_number = %s
                order by right_type, coalesce(registration_number, id::text), application_date desc nulls last
            ) p order by application_date desc nulls last limit 30""", cn)
        workplace = _one(conn, "select * from gbiz_workplace where corporate_number = %s order by last_updated desc nulls last limit 1", cn)
        offices = _all(conn, """
            select office_name, office_address, insured_count, closed_date from gbiz_offices
            where corporate_number = %s order by (closed_date is null) desc, insured_count desc nulls last limit 30""", cn)
        changes = _all(conn, """
            select ch.update_date, ch.change_date, p.label as process_label, ch.name,
                   coalesce(ch.prefecture_name, '') || coalesce(ch.city_name, '') || coalesce(ch.street_number, '') as address,
                   ch.change_cause
            from corporation_changes ch left join code_nta_process p on p.code = ch.process
            where ch.corporate_number = %s order by ch.update_date desc, ch.sequence_number desc limit 50""", cn)
        successor = None
        if corp["successor_corporate_number"]:
            successor = _one(conn, "select corporate_number, name from corporations where corporate_number = %s",
                             corp["successor_corporate_number"])

    return {
        "corporation": corp, "successor": successor, "basic": basic, "insured": insured,
        "edinet": {"filers": filers, "report": report, "metrics": metrics, "officers": officers,
                   "texts": texts, "documents": documents},
        "gbiz_financials": gbiz_fin,
        "procurement": {"summary": awards_sum, "items": awards, "gbiz": gbiz_procurements},
        "subsidies": subsidies, "certifications": certifications, "commendations": commendations,
        "patents": {"by_type": patents_by_type, "items": patents},
        "workplace": workplace, "offices": offices, "changes": changes,
    }


@app.get("/api/stats")
def stats():
    with _conn() as conn:
        rows = _all(conn, """
            select relname, greatest(reltuples, 0)::bigint as n from pg_class
            where relname in ('corporations', 'edinet_documents', 'procurement_awards', 'gbiz_patents', 'gbiz_subsidies')""")
    return {r["relname"]: r["n"] for r in rows}


@app.get("/")
@app.get("/c/{cn}")
@app.get("/subsidies")
@app.get("/subsidies/{sub_id}")
@app.get("/watchlist")
@app.get("/compare")
def index(cn: str | None = None, sub_id: str | None = None):
    return FileResponse(STATIC / "index.html")


def main() -> None:
    import uvicorn

    uvicorn.run("web.server:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), reload=False)
