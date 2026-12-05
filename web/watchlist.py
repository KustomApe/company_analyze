"""ウォッチリスト API。"""

from __future__ import annotations

import re

from fastapi import APIRouter, Body, HTTPException, Query

from etl.watchlist import events, financial_flags

router = APIRouter(prefix="/api/watchlist")


def _cn(cn: str) -> str:
    if not re.fullmatch(r"\d{13}", cn):
        raise HTTPException(400, "法人番号は13桁の数字です")
    return cn


@router.get("")
def list_watchlist(days: int = Query(90, ge=1, le=730)):
    from .server import _conn

    with _conn() as conn:
        items = conn.execute("""
            select w.corporate_number, c.name, c.address, c.close_date, w.note, w.added_at, w.last_seen_at,
                   ef.securities_code, (ef.listing_status = '上場') as is_listed, ef.industry
            from watchlist w join corporations c using (corporate_number)
            left join lateral (
                select securities_code, listing_status, industry from edinet_filers e
                where e.corporate_number = w.corporate_number order by (e.listing_status = '上場') desc limit 1
            ) ef on true
            order by c.name""").fetchall()
        evs = events(conn, days)
        flags = financial_flags(conn, [i["corporate_number"] for i in items])
    for i in items:
        mine = [e for e in evs if e["corporate_number"] == i["corporate_number"]]
        i["flags"] = flags.get(i["corporate_number"], [])
        i["new_count"] = sum(e["is_new"] for e in mine)
        i["event_count"] = len(mine)
        i["latest_at"] = mine[0]["at"] if mine else None
    names = {i["corporate_number"]: i["name"] for i in items}
    for e in evs:
        e["company"] = names.get(e["corporate_number"])
    return {"items": items, "events": evs, "days": days, "new_total": sum(e["is_new"] for e in evs)}


@router.get("/count")
def new_count():
    from .server import _conn

    with _conn() as conn:
        n_items = conn.execute("select count(*) as n from watchlist").fetchone()["n"]
        n_new = sum(e["is_new"] for e in events(conn, 90)) if n_items else 0
    return {"items": n_items, "new": n_new}


@router.post("/seen")
def mark_seen():
    from .server import _conn

    with _conn() as conn:
        conn.execute("update watchlist set last_seen_at = now()")
    return {"ok": True}


@router.get("/{cn}")
def status(cn: str):
    from .server import _conn

    with _conn() as conn:
        row = conn.execute("select note, added_at from watchlist where corporate_number = %s", (_cn(cn),)).fetchone()
    return {"watched": row is not None, **(row or {})}


@router.put("/{cn}")
def add(cn: str, note: str | None = Body(None, embed=True)):
    from .server import _conn

    with _conn() as conn:
        if not conn.execute("select 1 from corporations where corporate_number = %s", (_cn(cn),)).fetchone():
            raise HTTPException(404, "法人が見つかりません")
        conn.execute("""
            insert into watchlist (corporate_number, note) values (%s, %s)
            on conflict (corporate_number) do update set note = coalesce(excluded.note, watchlist.note)""",
                     (cn, note.strip() if note else None))
    return {"watched": True}


@router.patch("/{cn}")
def set_note(cn: str, note: str = Body("", embed=True)):
    from .server import _conn

    with _conn() as conn:
        conn.execute("update watchlist set note = %s where corporate_number = %s", (note.strip() or None, _cn(cn)))
    return {"ok": True}


@router.delete("/{cn}")
def remove(cn: str):
    from .server import _conn

    with _conn() as conn:
        conn.execute("delete from watchlist where corporate_number = %s", (_cn(cn),))
    return {"watched": False}
