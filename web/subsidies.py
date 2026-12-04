"""補助金を探す: jGrants の補助金情報と、gBizINFO の交付実績を使う API。"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from etl.config import DATA_DIR

router = APIRouter(prefix="/api")

JSIC = {
    "A": "農業、林業", "B": "漁業", "C": "鉱業、採石業、砂利採取業", "D": "建設業", "E": "製造業",
    "F": "電気・ガス・熱供給・水道業", "G": "情報通信業", "H": "運輸業、郵便業", "I": "卸売業、小売業",
    "J": "金融業、保険業", "K": "不動産業、物品賃貸業", "L": "学術研究、専門・技術サービス業",
    "M": "宿泊業、飲食サービス業", "N": "生活関連サービス業、娯楽業", "O": "教育、学習支援業",
    "P": "医療、福祉", "Q": "複合サービス事業", "R": "サービス業（他に分類されないもの）", "S": "公務（他に分類されるものを除く）",
}
JSIC_BY_LABEL = {v: k for k, v in JSIC.items()}


# ---------------------------------------------------------------
# 本文 HTML のサニタイズ（許可したタグだけ残し、属性は href など最小限）
# ---------------------------------------------------------------
class _Sanitizer(HTMLParser):
    ALLOWED = {"p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li", "table", "thead", "tbody", "tr",
               "th", "td", "h1", "h2", "h3", "h4", "h5", "h6", "a", "span", "div", "blockquote", "hr"}
    VOID = {"br", "hr"}
    DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "noscript", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.DROP_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in self.ALLOWED:
            return
        if tag in {"h1", "h2", "h3"}:
            tag = "h4"
        extra = ""
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if re.match(r"^https?://", href, re.I):
                extra = f' href="{_esc(href)}" target="_blank" rel="noopener noreferrer"'
        elif tag in {"td", "th"}:
            a = dict(attrs)
            for k in ("colspan", "rowspan"):
                if (a.get(k) or "").isdigit():
                    extra += f' {k}="{a[k]}"'
        self.out.append(f"<{tag}{extra}>")
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in {"h1", "h2", "h3"}:
            tag = "h4"
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop()
                self.out.append(f"</{t}>")
                if t == tag:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(_esc(data))

    def result(self) -> str:
        return "".join(self.out) + "".join(f"</{t}>" for t in reversed(self.stack))


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def sanitize_html(html: str | None) -> str | None:
    if not html:
        return None
    p = _Sanitizer()
    p.feed(html)
    p.close()
    return p.result()


# ---------------------------------------------------------------
# 自社プロフィール（突き合わせに使う: 所在地・従業員数・業種）
# ---------------------------------------------------------------
def company_profile(conn, cn: str) -> dict | None:
    row = conn.execute(
        """
        select c.corporate_number, c.name, c.prefecture_name, c.prefecture_code,
               b.business_items, b.capital,
               coalesce(lf.employees::int, b.employee_count, ins.n::int) as employees,
               case when lf.employees is not null then 'EDINET'
                    when b.employee_count is not null then 'gBizINFO'
                    when ins.n is not null then '社会保険の被保険者数' end as employees_source
        from corporations c
        left join gbiz_basic b using (corporate_number)
        left join edinet_latest_financials lf using (corporate_number)
        left join lateral (select sum(insured_count) as n from gbiz_offices o
                           where o.corporate_number = c.corporate_number and o.closed_date is null) ins on true
        where c.corporate_number = %s
        """,
        (cn,),
    ).fetchone()
    if not row:
        return None
    items = row.pop("business_items") or ""
    m = re.match(r"^([A-T]):(.+)$", items)
    row["jsic"] = m[1] if m else None
    row["industry"] = m[2].strip() if m else None
    return row


# ---------------------------------------------------------------
# 一覧・検索
# ---------------------------------------------------------------
SORTS = {
    "deadline": "(s.acceptance_end < now()), s.acceptance_end nulls last",
    "new": "s.acceptance_start desc nulls last",
    "amount": "s.subsidy_max_limit desc nulls last, s.acceptance_end",
}


@router.get("/subsidies")
def search_subsidies(
    q: str = Query("", max_length=100),
    status: str = Query("open", pattern="^(open|upcoming|all)$"),
    pref: str | None = Query(None, max_length=10),
    employees: int | None = Query(None, ge=0),
    industry: str | None = Query(None, max_length=40),
    purpose: str | None = Query(None, max_length=60),
    cn: str | None = Query(None, pattern=r"^\d{13}$"),
    strict: bool = True,
    sort: str = Query("deadline", pattern="^(deadline|new|amount)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    from .server import _conn

    with _conn() as conn:
        profile = company_profile(conn, cn) if cn else None
        if cn and not profile:
            raise HTTPException(404, "法人が見つかりません")
        # 自社を選んだときは、明示指定が無い条件を自社の値で埋める
        if profile:
            pref = pref or profile["prefecture_name"]
            employees = employees if employees is not None else profile["employees"]
            industry = industry or profile["industry"]

        conds, params = [], {}
        if status == "open":
            conds.append("s.acceptance_end >= now() and (s.acceptance_start is null or s.acceptance_start <= now())")
        elif status == "upcoming":
            conds.append("s.acceptance_end >= now()")
        if q.strip():
            for i, word in enumerate(q.split()[:5]):
                params[f"w{i}"] = f"%{word}%"
                conds.append(f"(s.title ilike %(w{i})s or s.catch_phrase ilike %(w{i})s or s.detail_html ilike %(w{i})s"
                             f" or s.institution_name ilike %(w{i})s)")
        if purpose:
            params["purpose"] = purpose
            conds.append("%(purpose)s = any(s.purposes)")
        # 自社条件: strict なら条件に合わないものを除く。業種・地域は未設定（null）なら対象とみなす
        params.update(pref=pref, employees=employees, industry=industry)
        area_ok = "(%(pref)s::text is null or s.areas is null or s.areas && array['全国', %(pref)s::text])"
        emp_ok = ("(%(employees)s::int is null or ((s.employees_max is null or %(employees)s::int <= s.employees_max)"
                  " and (s.employees_min is null or %(employees)s::int >= s.employees_min)))")
        ind_ok = "(%(industry)s::text is null or s.industries is null or %(industry)s::text = any(s.industries))"
        if strict:
            conds += [area_ok, emp_ok, ind_ok]
        where = " and ".join(conds) or "true"
        params.update(limit=limit + 1, offset=offset)
        rows = conn.execute(
            f"""
            select s.id, s.title, s.catch_phrase, s.institution_name, s.target_area_search, s.areas,
                   s.target_number_of_employees, s.industries, s.purposes, s.subsidy_rate,
                   nullif(s.subsidy_max_limit, 0) as subsidy_max_limit,
                   s.acceptance_start, s.acceptance_end, s.request_reception_presence,
                   {area_ok} as area_ok, {emp_ok} as emp_ok, {ind_ok} as industry_ok
            from jgrants_subsidies s
            where {where}
            order by {SORTS[sort]}, s.id
            limit %(limit)s offset %(offset)s
            """,
            params,
        ).fetchall()
        total = conn.execute(f"select count(*) as n from jgrants_subsidies s where {where}", params).fetchone()["n"]
    for r in rows:  # 「全国+全都道府県」の長い列挙は表示用に縮める
        if r["areas"] and "全国" in r["areas"]:
            r["target_area_search"] = "全国"
        r.pop("areas")
    return {"items": rows[:limit], "has_more": len(rows) > limit, "total": total, "profile": profile,
            "applied": {"pref": pref, "employees": employees, "industry": industry}}


@router.get("/subsidies/meta")
def subsidies_meta():
    from .server import _conn

    with _conn() as conn:
        purposes = conn.execute("""
            select p as value, count(*) as n from jgrants_subsidies, unnest(purposes) p
            where acceptance_end >= now() - interval '365 days' group by 1 order by 2 desc""").fetchall()
        counts = conn.execute("""
            select count(*) filter (where acceptance_end >= now() and (acceptance_start is null or acceptance_start <= now())) as open,
                   count(*) filter (where acceptance_start > now()) as upcoming,
                   count(*) as total, max(listed_at) as updated_at
            from jgrants_subsidies""").fetchone()
    return {"purposes": purposes, "industries": list(JSIC.values()), "counts": counts}


@router.get("/subsidies/{sub_id}")
def subsidy_detail(sub_id: str, cn: str | None = Query(None, pattern=r"^\d{13}$")):
    from .server import _conn

    if not re.fullmatch(r"[A-Za-z0-9]{10,24}", sub_id):
        raise HTTPException(400, "不正な ID です")
    with _conn() as conn:
        s = conn.execute("select * from jgrants_subsidies where id = %s", (sub_id,)).fetchone()
        if not s:
            raise HTTPException(404, "補助金が見つかりません")
        s["detail_html"] = sanitize_html(s["detail_html"])
        s["files"] = [{"index": i, "kind": f["kind"], "name": f["name"], "size": f["size"]}
                      for i, f in enumerate(s["files"] or [])]
        if s["subsidy_max_limit"] == 0:
            s["subsidy_max_limit"] = None
        if s["areas"] and "全国" in s["areas"]:
            s["target_area_search"] = "全国"
        # gBizINFO の交付実績から、名前の近い制度の実績を引く
        program = conn.execute("select normalize_program_name(%s) as p", (s["title"],)).fetchone()["p"]
        similar = []
        if program:
            conn.execute("select set_limit(0.35)")
            similar = conn.execute("""
                select program, corps, amount_total, last_date, similarity(program, %(p)s) as sim
                from subsidy_programs where program %% %(p)s
                order by sim desc, corps desc limit 5""", {"p": program}).fetchall()
        profile = company_profile(conn, cn) if cn else None
        segment = []
        if profile and similar and profile["jsic"]:
            segment = conn.execute("""
                select sum(corps)::int as corps from subsidy_program_segments
                where program = %s and jsic = %s and prefecture_code = %s""",
                (similar[0]["program"], profile["jsic"], profile["prefecture_code"])).fetchone()
    return {"subsidy": s, "similar_programs": similar, "profile": profile,
            "segment_corps": segment["corps"] if segment else None}


@router.get("/subsidies/{sub_id}/files/{index}")
def subsidy_file(sub_id: str, index: int):
    from .server import _conn

    if not re.fullmatch(r"[A-Za-z0-9]{10,24}", sub_id):
        raise HTTPException(400, "不正な ID です")
    with _conn() as conn:
        row = conn.execute("select files from jgrants_subsidies where id = %s", (sub_id,)).fetchone()
    files = (row or {}).get("files") or []
    if not 0 <= index < len(files):
        raise HTTPException(404, "ファイルがありません")
    path = (DATA_DIR / files[index]["path"]).resolve()
    base = (DATA_DIR / "raw" / "jgrants" / "files").resolve()
    if base not in path.parents or not path.exists():
        raise HTTPException(404, "ファイルがありません")
    return FileResponse(path, filename=files[index]["name"], content_disposition_type="inline")


@router.get("/company/{cn}/subsidy-peers")
def subsidy_peers(cn: str):
    """同じ業種・同じ都道府県の法人が過去に交付を受けた制度（gBizINFO）。"""
    from .server import _conn

    if not re.fullmatch(r"\d{13}", cn):
        raise HTTPException(400, "法人番号は13桁の数字です")
    with _conn() as conn:
        profile = company_profile(conn, cn)
        if not profile:
            raise HTTPException(404, "法人が見つかりません")
        if not profile["jsic"]:
            return {"profile": profile, "items": [], "scope": None}
        items = conn.execute("""
            select program, sum(corps)::int as corps, sum(amount_total) as amount_total, max(last_date) as last_date
            from subsidy_program_segments where jsic = %s and prefecture_code = %s
            group by 1 order by 2 desc limit 20""", (profile["jsic"], profile["prefecture_code"])).fetchall()
        scope = "same_pref"
        if len(items) < 5:  # 同県で少なければ全国の同業
            items = conn.execute("""
                select program, sum(corps)::int as corps, sum(amount_total) as amount_total, max(last_date) as last_date
                from subsidy_program_segments where jsic = %s group by 1 order by 2 desc limit 20""",
                (profile["jsic"],)).fetchall()
            scope = "nationwide"
    return {"profile": profile, "items": items, "scope": scope}


# ---------------------------------------------------------------
# 公募要領の AI 要約（Claude）
# ---------------------------------------------------------------
import threading  # noqa: E402

_ai_locks: dict[str, threading.Lock] = {}


def _ai_row(conn, sub_id: str):
    return conn.execute(
        """select a.model, a.source_files, a.content, a.input_tokens, a.output_tokens, a.created_at,
                  (a.source_fetched_at < s.detail_fetched_at) as outdated
           from jgrants_ai_summaries a join jgrants_subsidies s on s.id = a.subsidy_id
           where a.subsidy_id = %s""",
        (sub_id,),
    ).fetchone()


def _with_cost(row):
    if row:
        from etl.subsidy_ai import cost_usd

        row["cost_usd"] = round(cost_usd(row["input_tokens"], row["output_tokens"]), 3)
    return row


@router.get("/subsidies/{sub_id}/ai")
def subsidy_ai_get(sub_id: str):
    from etl.subsidy_ai import _pick_pdfs, credentials_available

    from .server import _conn

    if not re.fullmatch(r"[A-Za-z0-9]{10,24}", sub_id):
        raise HTTPException(400, "不正な ID です")
    with _conn() as conn:
        files = (conn.execute("select files from jgrants_subsidies where id = %s", (sub_id,)).fetchone() or {}).get("files") or []
        row = _ai_row(conn, sub_id)
    pdfs = _pick_pdfs(files)
    return {"summary": _with_cost(row), "credentials": credentials_available(),
            "pdfs": [{"name": f["name"], "kind": f["kind"], "size": f["size"]} for f in pdfs],
            "generating": sub_id in _ai_locks and _ai_locks[sub_id].locked()}


@router.post("/subsidies/{sub_id}/ai")
def subsidy_ai_generate(sub_id: str):
    import anthropic

    from etl.subsidy_ai import credentials_available, summarize

    from .server import _conn

    if not re.fullmatch(r"[A-Za-z0-9]{10,24}", sub_id):
        raise HTTPException(400, "不正な ID です")
    if not credentials_available():
        raise HTTPException(503, "Anthropic API の認証情報がありません。.env に ANTHROPIC_API_KEY を設定するか、ant auth login を実行してください")
    lock = _ai_locks.setdefault(sub_id, threading.Lock())
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "この補助金の要約は作成中です")
    try:
        summarize(sub_id)
    except anthropic.AuthenticationError:
        raise HTTPException(401, "Anthropic API の認証に失敗しました（キーを確認してください）")
    except anthropic.PermissionDeniedError:
        raise HTTPException(403, "この API キーにはモデルを使う権限がありません")
    except anthropic.RateLimitError:
        raise HTTPException(429, "Anthropic API の利用上限に達しました。しばらく待ってから再実行してください")
    except anthropic.BadRequestError as e:
        raise HTTPException(400, f"API がリクエストを受け付けませんでした: {e.message}")
    except anthropic.APIStatusError as e:
        raise HTTPException(502, f"Anthropic API エラー（{e.status_code}）")
    except anthropic.APIConnectionError:
        raise HTTPException(502, "Anthropic API に接続できませんでした")
    except (ValueError, RuntimeError) as e:
        raise HTTPException(422, str(e))
    finally:
        lock.release()
    with _conn() as conn:
        row = _ai_row(conn, sub_id)
    return {"summary": _with_cost(row)}
