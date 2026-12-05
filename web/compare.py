"""企業の比較（2〜4社を並べる）と同業他社の自動提案。外部 API は使わず、手元の DB だけで作る。"""

from __future__ import annotations

import math
import re

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api")


def _f(v):
    return None if v is None else float(v)


def _ratio(a, b):
    a, b = _f(a), _f(b)
    return None if a is None or not b else a / b


# ---------------------------------------------------------------
# 比較
# ---------------------------------------------------------------
BASE_SQL = """
select c.corporate_number, c.name, c.prefecture_name, c.address, c.close_date, k.label as kind,
       b.capital, b.employee_count, b.established_date, b.founding_year, b.business_items, b.business_summary,
       ef.securities_code, ef.industry as edinet_industry, (ef.listing_status = '上場') as is_listed,
       (select sum(insured_count) from gbiz_offices o where o.corporate_number = c.corporate_number and o.closed_date is null) as insured_count,
       (select count(distinct coalesce(registration_number, id::text)) from gbiz_patents p where p.corporate_number = c.corporate_number) as patents,
       (select count(*) from gbiz_certifications g where g.corporate_number = c.corporate_number) as certifications,
       (select count(*) from gbiz_subsidies s where s.corporate_number = c.corporate_number) as subsidies,
       pa.n as awards, pa.total as awards_total
from corporations c
left join code_corporation_kind k on k.code = c.kind
left join gbiz_basic b using (corporate_number)
left join lateral (select securities_code, industry, listing_status from edinet_filers e
                   where e.corporate_number = c.corporate_number order by (e.listing_status = '上場') desc limit 1) ef on true
left join lateral (select count(*) as n, sum(award_amount) as total from procurement_awards a
                   where a.corporate_number = c.corporate_number) pa on true
where c.corporate_number = %s
"""

# 最新の有報の5期分（連結があれば連結）
HISTORY_SQL = """
select m.period_key, m.consolidated, m.net_sales, m.ordinary_income, m.net_income, m.net_assets, m.total_assets,
       m.equity_ratio, m.roe, m.operating_cf, m.employees, r.period_end,
       (r.period_end - r.period_start) as days
from edinet_latest_annual_reports r
join edinet_key_metrics m on m.doc_id = r.doc_id
where r.corporate_number = %s
"""

GBIZ_FIN_SQL = """
select fiscal_period, periods_ago, net_sales, ordinary_profit as ordinary_income, net_income, net_assets, total_assets,
       employee_count as employees
from gbiz_financials where corporate_number = %s and periods_ago is not null order by periods_ago limit 5
"""


def _years_back(period_key: str) -> int:
    return 0 if period_key == "CurrentYear" else int(period_key[5])


def company_row(conn, cn: str) -> dict | None:
    c = conn.execute(BASE_SQL, (cn,)).fetchone()
    if not c:
        return None
    hist = conn.execute(HISTORY_SQL, (cn,)).fetchall()
    source = None
    if hist:
        cons = [h for h in hist if h["consolidated"]]
        use = cons if any(h["period_key"] == "CurrentYear" for h in cons) else [h for h in hist if not h["consolidated"]]
        use.sort(key=lambda h: _years_back(h["period_key"]))
        end = use[0]["period_end"] if use else None
        series = [{"years_back": _years_back(h["period_key"]), **{k: _f(h[k]) for k in
                   ("net_sales", "ordinary_income", "net_income", "net_assets", "total_assets", "equity_ratio", "roe", "operating_cf", "employees")}}
                  for h in use]
        days = use[0]["days"] if use else None
        source = {"name": "EDINET 有価証券報告書", "consolidated": bool(use and use[0]["consolidated"]),
                  "period_end": end.isoformat() if end else None,
                  # 決算期の変更などで12か月でない期は前期比が大きくぶれる
                  "irregular_months": round((days + 1) / 30.4) if days is not None and not 350 <= days <= 371 else None}
    else:
        rows = conn.execute(GBIZ_FIN_SQL, (cn,)).fetchall()
        series = [{"years_back": r["periods_ago"], **{k: _f(r[k]) for k in
                   ("net_sales", "ordinary_income", "net_income", "net_assets", "total_assets", "employees")}} for r in rows]
        if rows:
            source = {"name": "gBizINFO 財務情報", "consolidated": False, "period_end": rows[0]["fiscal_period"]}
    cur = series[0] if series and series[0]["years_back"] == 0 else (series[0] if series else {})
    prev = next((s for s in series if s["years_back"] == cur.get("years_back", 0) + 1), {}) if cur else {}
    m = re.match(r"^([A-T]):(.+)$", c.pop("business_items") or "")
    employees = cur.get("employees") or _f(c["employee_count"]) or _f(c["insured_count"])
    return {
        **{k: c[k] for k in ("corporate_number", "name", "prefecture_name", "address", "close_date", "kind",
                             "established_date", "founding_year", "business_summary", "securities_code", "is_listed")},
        "jsic": m[1] if m else None,
        "industry": c["edinet_industry"] or (m[2].strip() if m else None),
        "capital": _f(c["capital"]),
        "employees": employees,
        "employees_source": "有報" if cur.get("employees") else "gBizINFO" if c["employee_count"] else "社会保険" if c["insured_count"] else None,
        "fin_source": source,
        "fin": {
            "net_sales": cur.get("net_sales"), "ordinary_income": cur.get("ordinary_income"), "net_income": cur.get("net_income"),
            "net_assets": cur.get("net_assets"), "total_assets": cur.get("total_assets"), "operating_cf": cur.get("operating_cf"),
            "equity_ratio": cur.get("equity_ratio") if cur.get("equity_ratio") is not None else _ratio(cur.get("net_assets"), cur.get("total_assets")),
            "roe": cur.get("roe"),
            "ordinary_margin": _ratio(cur.get("ordinary_income"), cur.get("net_sales")),
            "net_margin": _ratio(cur.get("net_income"), cur.get("net_sales")),
            "sales_growth": (lambda r: None if r is None else r - 1)(_ratio(cur.get("net_sales"), prev.get("net_sales"))),
            "sales_per_employee": _ratio(cur.get("net_sales"), employees),
        },
        "sales_history": [{"years_back": s["years_back"], "net_sales": s["net_sales"]} for s in series],
        "patents": c["patents"], "certifications": c["certifications"], "subsidies": c["subsidies"],
        "awards": c["awards"], "awards_total": _f(c["awards_total"]),
    }


@router.get("/compare")
def compare(cn: str = Query(..., description="カンマ区切りの法人番号（最大4社）")):
    from .server import _conn

    cns = list(dict.fromkeys(x.strip() for x in cn.split(",") if x.strip()))
    if not cns or len(cns) > 4 or not all(re.fullmatch(r"\d{13}", x) for x in cns):
        raise HTTPException(400, "法人番号（13桁）を1〜4件、カンマ区切りで指定してください")
    with _conn() as conn:
        rows = [company_row(conn, x) for x in cns]
    missing = [x for x, r in zip(cns, rows) if r is None]
    if missing:
        raise HTTPException(404, f"法人が見つかりません: {', '.join(missing)}")
    return {"items": rows}


# ---------------------------------------------------------------
# 同業他社
# ---------------------------------------------------------------
LISTED_PEERS_SQL = """
select f.corporate_number, f.name, f.securities_code, lf.net_sales, lf.employees,
       (f.corporate_number is not null) as ok
from edinet_filers f
join edinet_latest_financials lf using (corporate_number)
where f.listing_status = '上場' and f.industry = %(industry)s and f.corporate_number <> %(cn)s
"""

GBIZ_PEERS_SQL = """
select b.corporate_number, c.name, c.prefecture_name, c.prefecture_code = %(pref)s as same_pref,
       b.employee_count as employees, b.capital
from gbiz_basic b join corporations c using (corporate_number)
where left(b.business_items, 1) = %(jsic)s and b.business_items is not null
  and b.employee_count between %(lo)s and %(hi)s
  and c.close_date is null and b.corporate_number <> %(cn)s
order by (c.prefecture_code = %(pref)s) desc, abs(ln(greatest(b.employee_count, 1)) - ln(%(emp)s)),
         (b.business_summary is not null) desc, b.capital desc nulls last
limit 60
"""


def _closeness(a, b) -> float:
    if not a or not b or a <= 0 or b <= 0:
        return 9.0
    return abs(math.log(a) - math.log(b))


@router.get("/company/{cn}/peers")
def peers(cn: str, limit: int = Query(8, ge=1, le=20)):
    from .server import _conn

    if not re.fullmatch(r"\d{13}", cn):
        raise HTTPException(400, "法人番号は13桁の数字です")
    with _conn() as conn:
        me = company_row(conn, cn)
        if not me:
            raise HTTPException(404, "法人が見つかりません")
        out, basis = [], None
        if me["is_listed"] and me["industry"]:
            # 上場企業: 同じ業種（東証33業種）の上場企業から売上規模が近い順
            rows = conn.execute(LISTED_PEERS_SQL, {"industry": me["industry"], "cn": cn}).fetchall()
            size = me["fin"]["net_sales"]
            rows.sort(key=lambda r: _closeness(_f(r["net_sales"]), size) if size else -(_f(r["net_sales"]) or 0))
            out = [{"corporate_number": r["corporate_number"], "name": r["name"], "is_listed": True,
                    "securities_code": r["securities_code"], "net_sales": _f(r["net_sales"]), "employees": _f(r["employees"])}
                   for r in rows[:limit]]
            basis = f"同じ業種（{me['industry']}）の上場企業から、売上高が近い順"
        elif me["jsic"] and me["employees"]:
            # 非上場: 同じ業種（産業分類の大分類）で従業員数が近い会社。同じ都道府県を優先
            emp = me["employees"]
            pref = conn.execute("select prefecture_code from corporations where corporate_number = %s", (cn,)).fetchone()["prefecture_code"]
            rows = conn.execute(GBIZ_PEERS_SQL, {"jsic": me["jsic"], "cn": cn, "pref": pref, "emp": emp,
                                                 "lo": max(1, int(emp / 2)), "hi": int(emp * 2) + 1}).fetchall()
            out = [{"corporate_number": r["corporate_number"], "name": r["name"], "is_listed": False,
                    "prefecture_name": r["prefecture_name"], "same_pref": r["same_pref"],
                    "employees": _f(r["employees"]), "capital": _f(r["capital"])} for r in rows[:limit]]
            basis = f"同じ業種（{me['industry']}）で従業員数が近い会社（{me['prefecture_name']}を優先）"
    return {"basis": basis, "items": out}
