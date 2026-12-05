"""ウォッチリストの会社に起きた出来事（法人情報の変更・開示書類・業績の悪化）をまとめる。

Web 画面（web/watchlist.py）と CLI（etl watch）の両方から使う。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from psycopg.rows import dict_row

# 国税庁の処理区分 → 重要度（bad: 閉鎖・合併など、warn: 名称・所在地の変更）
NTA_LEVEL = {"11": "warn", "12": "warn", "13": "warn", "21": "bad", "71": "bad", "81": "bad", "99": "bad", "22": "warn"}
# EDINET 書類種別 → 重要度
DOC_LEVEL = {"180": "warn", "190": "warn", "350": "warn", "360": "warn"} | {str(c): "warn" for c in range(240, 350, 10)}
DOC_SKIP = {"135", "136"}  # 確認書は件数が多く情報が少ないので出さない

EVENTS_SQL = """
with w as (select corporate_number, last_seen_at from watchlist where (%(cn)s::text is null or corporate_number = %(cn)s)),
codes as (select f.edinet_code, f.corporate_number from edinet_filers f join w using (corporate_number)),
docs as (
    -- 自社が提出した書類
    select d.*, w.corporate_number as cn, w.last_seen_at, false as about_company
    from edinet_documents d join w on w.corporate_number = d.corporate_number
    where d.submitted_at >= %(since)s
    union all
    -- 他社が自社について出した書類（大量保有報告書・公開買付届出書など）
    select d.*, c.corporate_number, w.last_seen_at, true
    from edinet_documents d
    join codes c on c.edinet_code = coalesce(d.subject_edinet_code, d.issuer_edinet_code)
    join w on w.corporate_number = c.corporate_number
    where d.submitted_at >= %(since)s and d.corporate_number is distinct from c.corporate_number
)
select * from (
    select 'nta' as source, ch.corporate_number, ch.update_date::timestamp as at, ch.process as code,
           p.label as label, ch.name as name,
           concat_ws('', ch.prefecture_name, ch.city_name, ch.street_number, ch.address_outside) as address,
           ch.successor_corporate_number as successor,
           null::text as doc_id, null::text as description, null::text as filer_name, false as about_company,
           null::text as target_name,
           ch.update_date > (w.last_seen_at at time zone 'Asia/Tokyo')::date as is_new
    from corporation_changes ch join w using (corporate_number)
    left join code_nta_process p on p.code = ch.process
    where ch.update_date >= %(since)s and ch.process <> '01'
    union all
    select 'edinet', d.cn, d.submitted_at, d.doc_type_code, t.label, null, null, null,
           d.doc_id, d.description, d.filer_name, d.about_company,
           case when not d.about_company then tf.name end,
           d.submitted_at > (d.last_seen_at at time zone 'Asia/Tokyo')
    from docs d
    left join code_edinet_doc_type t on t.code = d.doc_type_code
    left join edinet_filers tf on tf.edinet_code = coalesce(d.subject_edinet_code, d.issuer_edinet_code)
         and tf.corporate_number is distinct from d.cn
    where d.withdrawal_status = '0' and d.doc_type_code <> all(%(skip)s)
) e
order by at desc, corporate_number
limit 500
"""


def events(conn, days: int = 90, cn: str | None = None) -> list[dict]:
    since = date.today() - timedelta(days=days)
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(EVENTS_SQL, {"cn": cn, "since": since, "skip": list(DOC_SKIP)}).fetchall()
    for r in rows:
        r["level"] = (NTA_LEVEL if r["source"] == "nta" else DOC_LEVEL).get(r["code"] or "", "info")
        if r["source"] == "edinet" and r["about_company"]:
            r["level"] = "warn"  # 他社が出した大量保有報告・公開買付など
    return rows


FLAGS_SQL = """
select r.corporate_number, r.doc_id, r.period_end, r.submitted_at, m.period_key, m.consolidated,
       m.net_sales, m.net_income, m.net_assets, m.equity_ratio, m.operating_cf
from edinet_latest_annual_reports r
join edinet_key_metrics m on m.doc_id = r.doc_id and m.period_key in ('CurrentYear', 'Prior1Year')
where r.corporate_number = any(%s)
"""


def financial_flags(conn, cns: list[str]) -> dict[str, list[dict]]:
    """最新の有価証券報告書から、業績悪化の兆し（減収・赤字転落・債務超過など）を拾う。"""
    if not cns:
        return {}
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(FLAGS_SQL, (cns,)).fetchall()
    by: dict[str, dict] = {}
    for r in rows:
        by.setdefault(r["corporate_number"], {}).setdefault(r["consolidated"], {})[r["period_key"]] = r
    out: dict[str, list[dict]] = {}
    for cn, sets in by.items():
        # 連結があれば連結（有報の主たる数値）、無ければ個別
        s = sets.get(True) if "CurrentYear" in sets.get(True, {}) else sets.get(False, {})
        cur, prev = s.get("CurrentYear"), s.get("Prior1Year")
        if not cur:
            continue
        flags = []
        basis = "連結" if cur["consolidated"] else "個別"
        if prev and cur["net_sales"] and prev["net_sales"] and prev["net_sales"] > 0:
            ch = cur["net_sales"] / prev["net_sales"] - 1
            if ch <= -0.1:
                flags.append({"level": "warn", "text": f"売上高が前期比 {ch * 100:.0f}%"})
        if cur["net_income"] is not None and cur["net_income"] < 0:
            if prev and prev["net_income"] is not None and prev["net_income"] >= 0:
                flags.append({"level": "bad", "text": "当期純損益が赤字に転落"})
            else:
                flags.append({"level": "warn", "text": "当期純損益が赤字"})
        if cur["net_assets"] is not None and cur["net_assets"] < 0:
            flags.append({"level": "bad", "text": "債務超過（純資産がマイナス）"})
        elif cur["equity_ratio"] is not None and cur["equity_ratio"] < 0.1:
            flags.append({"level": "warn", "text": f"自己資本比率 {cur['equity_ratio'] * 100:.1f}%"})
        if cur["operating_cf"] is not None and cur["operating_cf"] < 0:
            flags.append({"level": "warn", "text": "営業キャッシュフローがマイナス"})
        if flags:
            for f in flags:
                f["basis"] = f"{basis}・{cur['period_end']:%Y/%m} 期"
            out[cn] = flags
    return out


def digest(days: int = 7) -> None:
    """CLI 用: 直近 days 日の出来事を会社ごとに表示する。"""
    from .db import connect

    with connect() as conn:
        names = dict(conn.execute(
            "select w.corporate_number, c.name from watchlist w join corporations c using (corporate_number)").fetchall())
        if not names:
            print("ウォッチリストに会社がありません（Web 画面の企業ページから追加できます）")
            return
        evs = events(conn, days)
        flags = financial_flags(conn, list(names))
    mark = {"bad": "!!", "warn": "! ", "info": "  "}
    print(f"ウォッチリスト {len(names)} 社 ／ 直近 {days} 日の出来事 {len(evs)} 件")
    for cn, name in sorted(names.items(), key=lambda x: x[1]):
        mine = [e for e in evs if e["corporate_number"] == cn]
        if not mine and cn not in flags:
            continue
        print(f"\n{name}（{cn}）")
        for f in flags.get(cn, []):
            print(f"  {mark[f['level']]} 業績: {f['text']}（{f['basis']}）")
        for e in mine:
            at = e["at"].strftime("%Y/%m/%d") if isinstance(e["at"], datetime) else e["at"]
            what = e["label"] or e["code"]
            if e["source"] == "edinet":
                what = f"{e['description'] or what}" + (f"（提出: {e['filer_name']}）" if e["about_company"] else "") \
                    + (f"（対象: {e['target_name']}）" if e["target_name"] else "")
            elif e["name"] and e["code"] == "11":
                what += f" → {e['name']}"
            elif e["address"] and e["code"] in ("12", "13"):
                what += f" → {e['address']}"
            print(f"  {mark[e['level']]} {at} {what}")
