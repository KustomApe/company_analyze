"""jGrants（デジタル庁）公開 API から補助金情報を取り込む。

API: https://developers.digital.go.jp/documents/jgrants/api/
- 一覧: GET /exp/v1/public/subsidies?keyword=&sort=&order=&acceptance=
  keyword は必須（2文字以上）なので、汎用的な語を複数投げて和集合を取る。
- 詳細: GET /exp/v1/public/subsidies/id/{id}
  公募要領などの添付ファイルが base64 で入っているので、ファイルに書き出して DB には名前だけ持つ。
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import DATA_DIR
from .db import connect
from .http import UA

API = "https://api.jgrants-portal.go.jp/exp/v1/public"
PAUSE = 1.0
FILES_DIR = DATA_DIR / "raw" / "jgrants" / "files"

# 一覧取得に使う語（どれかを含めば拾える）
KEYWORDS = ["補助", "助成", "支援", "事業", "交付", "奨励", "給付", "促進", "推進", "対策", "補給", "制度", "導入", "整備", "開発"]

FILE_KINDS = {
    "application_guidelines": "公募要領",
    "outline_of_grant": "交付要綱",
    "application_form": "申請様式",
}


def _get(path: str, params: dict | None = None, retries: int = 3) -> dict:
    url = f"{API}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as res:
                data = json.load(res)
            time.sleep(PAUSE)
            return data
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == retries - 1:
                raise RuntimeError(f"jGrants API エラー: {path}: {e}") from e
            time.sleep(5 * (attempt + 1))
    raise AssertionError


def _ts(v: str | None) -> str | None:
    return v or None


def sync_list() -> int:
    """一覧（受付終了分も含む）を取り込み、補助金IDを揃える。"""
    seen: dict[str, dict] = {}
    for kw in KEYWORDS:
        data = _get("/subsidies", {"keyword": kw, "sort": "created_date", "order": "DESC", "acceptance": 0})
        rows = data.get("result") or []
        for r in rows:
            seen[r["id"]] = r
        print(f"  「{kw}」: {len(rows):,} 件（累計 {len(seen):,}）")
    with connect() as conn, conn.cursor() as cur:
        for r in seen.values():
            cur.execute(
                """
                insert into jgrants_subsidies (id, name, title, target_area_search, target_number_of_employees,
                    subsidy_max_limit, acceptance_start, acceptance_end, institution_name, listed_at)
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                on conflict (id) do update set
                    name = excluded.name, title = excluded.title,
                    target_area_search = excluded.target_area_search,
                    target_number_of_employees = excluded.target_number_of_employees,
                    subsidy_max_limit = excluded.subsidy_max_limit,
                    acceptance_start = excluded.acceptance_start, acceptance_end = excluded.acceptance_end,
                    institution_name = coalesce(excluded.institution_name, jgrants_subsidies.institution_name),
                    listed_at = now()
                """,
                (r["id"], r.get("name"), r.get("title") or "", r.get("target_area_search"),
                 r.get("target_number_of_employees"), r.get("subsidy_max_limit"),
                 _ts(r.get("acceptance_start_datetime")), _ts(r.get("acceptance_end_datetime")),
                 r.get("institution_name")),
            )
        conn.commit()
    print(f"jGrants 一覧: {len(seen):,} 件")
    return len(seen)


def _safe_name(name: str) -> str:
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", name).strip(". ") or "file"
    return name[:150]


def _save_files(sub_id: str, detail: dict) -> list[dict]:
    out = []
    for key, kind in FILE_KINDS.items():
        for i, f in enumerate(detail.get(key) or []):
            name = f.get("name") or f"{kind}{i + 1}"
            raw = f.get("data")
            if not raw:
                continue
            content = base64.b64decode(raw)
            dest = FILES_DIR / sub_id / f"{key}_{i}_{_safe_name(name)}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            out.append({"kind": kind, "name": name, "path": str(dest.relative_to(DATA_DIR)), "size": len(content)})
    return out


def load_detail(conn, sub_id: str) -> None:
    data = _get(f"/subsidies/id/{sub_id}")
    rows = data.get("result") or []
    if not rows:
        return
    d = rows[0]
    files = _save_files(sub_id, d)
    conn.execute(
        """
        update jgrants_subsidies set
            name = %s, title = %s, catch_phrase = %s, detail_html = %s, use_purpose = %s, industry = %s,
            target_area_search = %s, target_area_detail = %s, target_number_of_employees = %s,
            subsidy_rate = %s, subsidy_max_limit = %s, acceptance_start = %s, acceptance_end = %s,
            project_end_deadline = %s, request_reception_presence = %s, is_enable_multiple_request = %s,
            institution_name = %s, front_url = %s, files = %s, detail_fetched_at = now()
        where id = %s
        """,
        (d.get("name"), d.get("title") or "", d.get("subsidy_catch_phrase"), d.get("detail"), d.get("use_purpose"),
         d.get("industry"), d.get("target_area_search"), d.get("target_area_detail"),
         d.get("target_number_of_employees"), d.get("subsidy_rate"), d.get("subsidy_max_limit"),
         _ts(d.get("acceptance_start_datetime")), _ts(d.get("acceptance_end_datetime")),
         _ts(d.get("project_end_deadline")), d.get("request_reception_presence"),
         d.get("is_enable_multiple_request"), d.get("institution_name"), d.get("front_subsidy_detail_page_url"),
         json.dumps(files, ensure_ascii=False), sub_id),
    )


def sync_details(days_back: int = 365, refresh_hours: int = 24, limit: int | None = None) -> None:
    """受付中・受付予定と、終了から days_back 日以内のものの詳細を取る。

    受付中のものは refresh_hours ごとに取り直す（内容が更新されることがある）。
    """
    with connect() as conn:
        ids = [r[0] for r in conn.execute(
            """
            select id from jgrants_subsidies
            where (acceptance_end is null or acceptance_end >= now() - make_interval(days => %s))
              and (detail_fetched_at is null
                   or (acceptance_end >= now() and detail_fetched_at < now() - make_interval(hours => %s)))
            order by acceptance_end desc nulls first
            """ + (" limit %s" if limit else ""),
            (days_back, refresh_hours, limit) if limit else (days_back, refresh_hours),
        ).fetchall()]
        print(f"jGrants 詳細: {len(ids):,} 件を取得します")
        ok = ng = 0
        for i, sub_id in enumerate(ids, 1):
            try:
                load_detail(conn, sub_id)
                conn.commit()
                ok += 1
            except Exception as e:  # 1件の失敗で全体を止めない
                conn.rollback()
                ng += 1
                print(f"  失敗 {sub_id}: {str(e)[:200]}")
            if i % 50 == 0 or i == len(ids):
                print(f"  {i:,}/{len(ids):,}（成功 {ok:,} / 失敗 {ng:,}）")


def sync(days_back: int = 365, limit: int | None = None) -> None:
    sync_list()
    sync_details(days_back=days_back, limit=limit)
