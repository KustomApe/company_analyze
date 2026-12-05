"""fx_invester（株の CFD を paper で動かすボット）に渡す「会社の出来事」の JSON を書き出す。

fx_invester は deploy/corp_events.json を読み、公開買付（TOB）の期間中は新規を見送り、
大量保有報告は通知する。ここでは EDINET の提出書類から、その銘柄が対象になった書類を拾うだけで、
見送りの規則は fx_invester 側に置く（本体とバックテストで同じ規則を使うため）。

銘柄は fx_invester の銘柄コード（7203_JP など）で書く。日本の個別株（CfdOnStock）だけが対象。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from psycopg.rows import dict_row

JST = timezone(timedelta(hours=9))

# EDINET 書類種別 → fx_invester での種類
KIND = {
    "240": "tob", "250": "tob_amend", "260": "tob_withdraw", "270": "tob_result", "280": "tob_result_amend",
    "290": "tob_opinion", "300": "tob_opinion_amend", "310": "tob_answer", "320": "tob_answer_amend",
    "330": "tob_exempt", "340": "tob_exempt_amend",
    "350": "large_holding", "360": "large_holding_amend",
}

SQL = """
select f.securities_code, d.doc_id, d.doc_type_code, d.submitted_at, d.filer_name, d.description,
       d.edinet_code = f.edinet_code as self_filed
from edinet_filers f
join edinet_documents d on coalesce(d.subject_edinet_code, d.issuer_edinet_code) = f.edinet_code
where f.securities_code = any(%(sec)s)
  and d.doc_type_code = any(%(types)s)
  and d.withdrawal_status = '0'
  and d.submitted_at >= %(since)s
order by d.submitted_at, d.doc_id
"""


def codes_from_stocks(path: Path) -> list[str]:
    """fx_invester の deploy/stocks.json から、日本の個別株の銘柄コード（7203_JP など）を拾う。"""
    doc = json.loads(path.read_text(encoding="utf-8"))
    rows = doc.get("symbols") or doc.get("stocks") or []
    return [s["code"] for s in rows
            if s.get("market") == "JP" and s.get("asset_type") == "CfdOnStock" and s.get("code")]


def _sec_code(code: str) -> str:
    """7203_JP → EDINET の証券コード 72030（4 桁＋チェック用の 0）。"""
    base = code.split("_", 1)[0]
    if not (len(base) == 4 and base.isalnum()):
        raise ValueError(f"日本株の銘柄コードとして読めません: {code}")
    return base + "0"


def build(conn, codes: list[str], days: int = 400, today: date | None = None) -> dict:
    today = today or datetime.now(JST).date()
    since = today - timedelta(days=days)
    by_sec = {_sec_code(c): c for c in codes}
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(SQL, {"sec": list(by_sec), "types": list(KIND), "since": since}).fetchall()
        found = {r[0] for r in conn.execute(
            "select securities_code from edinet_filers where securities_code = any(%s)", (list(by_sec),)).fetchall()}
    events: dict[str, list[dict]] = {c: [] for c in codes}
    for r in rows:
        events[by_sec[r["securities_code"]]].append({
            "date": r["submitted_at"].date().isoformat(),
            "time": r["submitted_at"].strftime("%H:%M"),
            "kind": KIND[r["doc_type_code"]],
            "doc_type": r["doc_type_code"],
            "doc_id": r["doc_id"],
            "title": r["description"],
            "filer": r["filer_name"],
            "self": bool(r["self_filed"]),       # 自社株の公開買付など、会社自身が出した書類
        })
    return {
        "_comment": "company_analyze の `etl export-fx` が EDINET から書き出したもの。手で直さない（次の書き出しで消える）",
        "generated_at": datetime.now(JST).isoformat(timespec="seconds"),
        "since": since.isoformat(),
        "codes": codes,
        "missing": [c for c in codes if _sec_code(c) not in found],   # EDINET コードリストに無い（拾えていない）銘柄
        "events": events,
    }


def export(out: Path, codes: list[str], days: int = 400) -> dict:
    from .db import connect

    with connect() as conn:
        doc = build(conn, codes, days)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out)
    n = sum(len(v) for v in doc["events"].values())
    print(f"{out} に書き出しました（{len(codes)} 銘柄・{doc['since']} 以降の書類 {n} 件）")
    for c, evs in doc["events"].items():
        tob = [e for e in evs if e["kind"].startswith("tob")]
        lh = [e for e in evs if e["kind"].startswith("large_holding")]
        if evs:
            print(f"  {c}: 公開買付の書類 {len(tob)} 件・大量保有報告 {len(lh)} 件（最新 {evs[-1]['date']} {evs[-1]['title']}）")
    if doc["missing"]:
        print(f"  ! EDINET コードリストに無い銘柄: {', '.join(doc['missing'])}（`etl edinet codes` を確認）")
    return doc
