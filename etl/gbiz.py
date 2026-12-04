"""gBizINFO（経済産業省）一括ダウンロードの取り込み。

https://info.gbiz.go.jp/hojin/DownloadTop
アクセストークン（.env の GBIZ_API_TOKEN）が必要。
"""

from __future__ import annotations

import csv
import http.cookiejar
import io
import os
import re
import shutil
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

from .config import DATA_DIR
from .db import connect, drop_secondary_indexes, finish_run, recreate_indexes, start_run

BASE = "https://info.gbiz.go.jp/hojin"
UA = "company-analyze-etl/0.1 (local development)"
RAW_DIR = DATA_DIR / "raw" / "gbiz"

# downfile の値 → 内容
DATASETS = {
    "Kihonjoho": "基本情報",
    "Jigyousyojoho": "事業所情報",
    "TodokedeNinteijoho": "届出・認定情報",
    "Hyoshojoho": "表彰情報",
    "Hojokinjoho": "補助金情報",
    "Chotatsujoho": "調達情報",
    "Tokkyojoho": "特許情報",
    "Zaimujoho": "財務情報",
    "Shokubajoho": "職場情報",
}


def _token() -> str:
    token = os.environ.get("GBIZ_API_TOKEN", "").strip()
    if not token:
        raise SystemExit(".env に GBIZ_API_TOKEN を設定してください")
    return token


def download(dataset: str, overwrite: bool = False) -> Path:
    """1種類をダウンロードして data/raw/gbiz/ に保存する。同じ日付のファイルがあれば再取得しない。"""
    if dataset not in DATASETS:
        raise ValueError(f"unknown dataset: {dataset}")
    today = time.strftime("%Y%m%d")
    existing = sorted(RAW_DIR.glob(f"{dataset}_UTF-8_{today}.zip"))
    if existing and not overwrite:
        return existing[-1]

    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    opener.open(urllib.request.Request(f"{BASE}/DownloadTop", headers={"User-Agent": UA}), timeout=60).read()
    body = urllib.parse.urlencode({
        "downfile": dataset,
        "meta": "META",        # 1行目にヘッダを出力
        "downenc": "UTF-8",
        "apiToken": _token(),
        "isZip": "on",
        "downtype": "zip",
    }).encode()
    req = urllib.request.Request(
        f"{BASE}/Download", data=body,
        headers={"User-Agent": UA, "Referer": f"{BASE}/DownloadTop"},
    )
    with opener.open(req, timeout=1800) as res:
        m = re.search(r'filename="?([^";]+)', res.headers.get("Content-Disposition", ""))
        if not m:
            raise RuntimeError(
                f"{dataset}: zip が返ってきませんでした（トークンが無効の可能性があります）"
            )
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        dest = RAW_DIR / m.group(1)
        tmp = dest.with_name(dest.name + ".part")
        with open(tmp, "wb") as f:
            shutil.copyfileobj(res, f, length=1 << 20)
        tmp.rename(dest)
    print(f"saved {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    time.sleep(2)  # 公的サイトへの配慮
    return dest


def download_all() -> list[Path]:
    return [download(name) for name in DATASETS]


# ------------------------------------------------------------------
# 取り込み
# ------------------------------------------------------------------
# 各データセット: 投入先テーブルと「列名: SQL 式」。式の中の «見出し» は CSV の列に置き換わる。
# 見出しで列を引くので、CSV の列順が変わっても動く（見出しが無くなればエラーで止まる）。

META = {
    "key_info": "nullif(«キー情報», '')",
    "data_quality": "nullif(«データ品質», '')",
    "source": "nullif(«出典元», '')",
    "fetch_frequency": "nullif(«データ取込頻度», '')",
    "last_fetched": "safe_date(«最終取得日»)",
    "last_updated": "safe_date(«最終更新日»)",
}

_BASIC_FIELDS = [
    "代表者名称", "資本金", "従業員数", "企業規模詳細(男性)", "企業規模詳細(女性)", "事業概要",
    "WebサイトURL", "創業年", "事業種目", "設立年月日", "全省庁統一資格-資格等級", "全省庁統一資格-営業品目",
]

SPECS: dict[str, dict] = {
    "Kihonjoho": {
        "table": "gbiz_basic",
        "columns": {
            "representative_name": "nullif(«代表者名称», '')",
            "capital": "safe_numeric(«資本金»)",
            "employee_count": "safe_int(«従業員数»)",
            "employee_count_male": "safe_int(«企業規模詳細(男性)»)",
            "employee_count_female": "safe_int(«企業規模詳細(女性)»)",
            "business_summary": "nullif(«事業概要», '')",
            "website_url": "nullif(«WebサイトURL», '')",
            "founding_year": "safe_int(«創業年»)",
            "business_items": "nullif(«事業種目», '')",
            "established_date": "safe_date(«設立年月日»)",
            "qualification_grade": "nullif(«全省庁統一資格-資格等級», '')",
            "qualification_items": "nullif(«全省庁統一資格-営業品目», '')",
            "field_sources": "jsonb_strip_nulls(jsonb_build_object("
            + ", ".join(f"'{f}', nullif(«出典元-{f}», '')" for f in _BASIC_FIELDS)
            + "))",
            "last_updated": "safe_date(«最終更新日»)",
        },
        # 補足項目が1つも無い行（法人番号データと同じ内容だけの行）は捨てる
        "where": " or ".join(f"«{f}» <> ''" for f in _BASIC_FIELDS),
        "distinct": True,
    },
    "Jigyousyojoho": {
        "table": "gbiz_offices",
        "columns": {
            "office_name": "nullif(«名称», '')",
            "office_name_kana": "nullif(«名称(カナ)», '')",
            "office_address": "nullif(«事業所住所», '')",
            "office_address_kana": "nullif(«事業所住所(カナ)», '')",
            "insured_count": "safe_int(«被保険者数»)",
            "closed_date": "safe_date(«全喪年月日»)",
            **META,
        },
    },
    "TodokedeNinteijoho": {
        "table": "gbiz_certifications",
        "columns": {
            "certified_date": "safe_date(«証明日»)",
            "title": "nullif(«名称», '')",
            "target": "nullif(«対象», '')",
            "category": "nullif(«部門», '')",
            "issuer": "nullif(«発行元», '')",
            **META,
        },
    },
    "Hyoshojoho": {
        "table": "gbiz_commendations",
        "columns": {
            "certified_date": "safe_date(«証明日»)",
            "title": "nullif(«名称», '')",
            "target": "nullif(«対象», '')",
            "category": "nullif(«部門», '')",
            "issuer": "nullif(«発行元», '')",
            "note": "nullif(«備考», '')",
            **META,
        },
    },
    "Hojokinjoho": {
        "table": "gbiz_subsidies",
        "columns": {
            "certified_date": "safe_date(«証明日»)",
            "title": "nullif(«名称», '')",
            "amount": "safe_numeric(«金額»)",
            "target": "nullif(«対象», '')",
            "issuer": "nullif(«発行元», '')",
            **META,
        },
    },
    "Chotatsujoho": {
        "table": "gbiz_procurements",
        "columns": {
            "order_date": "safe_date(«受注日»)",
            "title": "nullif(«件名», '')",
            "amount": "safe_numeric(«落札価格»)",
            "ordering_org": "nullif(«組織名», '')",
            "note": "nullif(«備考», '')",
            **META,
        },
    },
    "Tokkyojoho": {
        "table": "gbiz_patents",
        "columns": {
            "right_type": "nullif(«特許/意匠/商標», '')",
            "registration_number": "nullif(«登録番号», '')",
            "application_date": "safe_date(«出願年月日»)",
            "fi_code": "nullif(«特許_FI分類_コード値», '')",
            "fi_label": "nullif(«特許_FI分類_コード値（日本語）», '')",
            "fterm_theme": "nullif(«特許_Fターム-テーマコード», '')",
            "design_class": "nullif(«意匠_意匠新分類_コード値», '')",
            "design_class_label": "nullif(«意匠_意匠新分類_コード値(日本語)», '')",
            "tm_class": "nullif(«商標_類_コード値», '')",
            "tm_class_label": "nullif(«商標_類_コード値(日本語)», '')",
            "title": "nullif(«発明の名称(等)/意匠に係る物品/表示用商標», '')",
            "document_url": "nullif(«文献固定アドレス», '')",
            **META,
        },
    },
    "Zaimujoho": {
        "table": "gbiz_financials",
        "columns": {
            "accounting_standard": "nullif(«会計基準», '')",
            "fiscal_period": "nullif(«事業年度», '')",
            "periods_ago": "safe_int(«回次»)",
            "net_sales": "safe_numeric(«売上高»)",
            "operating_revenue": "safe_numeric(«営業収益»)",
            "operating_income_revenue": "safe_numeric(«営業収入»)",
            "gross_operating_revenue": "safe_numeric(«営業総収入»)",
            "ordinary_revenue": "safe_numeric(«経常収益»)",
            "net_premiums_written": "safe_numeric(«正味収入保険料»)",
            "ordinary_profit": "safe_numeric(«経常利益又は経常損失（△）»)",
            "net_income": "safe_numeric(«当期純利益又は当期純損失（△）»)",
            "capital": "safe_numeric(«資本金»)",
            "net_assets": "safe_numeric(«純資産額»)",
            "total_assets": "safe_numeric(«総資産額»)",
            "employee_count": "safe_int(«従業員数»)",
            "major_shareholders": "(select jsonb_agg(jsonb_build_object('name', v.n, 'ratio', safe_numeric(v.r)) order by v.i)"
            " from (values "
            + ", ".join(f"({i}, «大株主{i}», «発行済株式総数に対する所有株式数の割合{i}»)" for i in range(1, 6))
            + ") v(i, n, r) where v.n <> '')",
            **META,
        },
    },
    "Shokubajoho": {
        "table": "gbiz_workplace",
        "columns": {
            "tenure_scope": "nullif(«平均継続勤務年数-範囲», '')",
            "avg_tenure_male": "safe_numeric(«平均継続勤務年数-男性»)",
            "avg_tenure_female": "safe_numeric(«平均継続勤務年数-女性»)",
            "avg_tenure_regular": "safe_numeric(«正社員の平均継続勤務年数»)",
            "avg_age": "safe_numeric(«従業員の平均年齢»)",
            "avg_overtime_hours": "safe_numeric(«月平均所定外労働時間»)",
            "female_ratio_scope": "nullif(«労働者に占める女性労働者の割合-範囲», '')",
            "female_worker_ratio": "safe_numeric(«労働者に占める女性労働者の割合»)",
            "female_managers": "safe_int(«女性管理職人数»)",
            "managers_total": "safe_int(«管理職全体人数（男女計）»)",
            "female_officers": "safe_int(«女性役員人数»)",
            "officers_total": "safe_int(«役員全体人数（男女計）»)",
            "childcare_eligible_male": "safe_int(«育児休業対象者数（男性）»)",
            "childcare_eligible_female": "safe_int(«育児休業対象者数（女性）»)",
            "childcare_taken_male": "safe_int(«育児休業取得者数（男性）»)",
            "childcare_taken_female": "safe_int(«育児休業取得者数（女性）»)",
            **META,
        },
    },
}


def _read_header(zip_path: Path) -> tuple[str, list[str]]:
    with zipfile.ZipFile(zip_path) as z:
        member = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(member) as f:
            line = io.TextIOWrapper(f, encoding="utf-8-sig", newline="").readline()
    return member, next(csv.reader([line]))


def _build_insert(spec: dict, header: list[str]) -> str:
    index = {h: i for i, h in enumerate(header)}

    def resolve(expr: str) -> str:
        def col(m: re.Match) -> str:
            name = m.group(1)
            if name not in index:
                raise RuntimeError(f"CSV に列「{name}」がありません（gBizINFO の形式が変わった可能性）")
            return f"c{index[name]}"
        return re.sub(r"«([^»]+)»", col, expr)

    cols = spec["columns"]
    corp = resolve("«法人番号»")
    select = ", ".join(resolve(e) for e in cols.values())
    where = f"{corp} ~ '^[0-9]{{13}}$'"
    if spec.get("where"):
        where += f" and ({resolve(spec['where'])})"
    distinct = f"distinct on ({corp}) " if spec.get("distinct") else ""
    order = f" order by {corp}, {resolve('«最終更新日»')} desc" if spec.get("distinct") else ""
    return (
        f"insert into {spec['table']} (corporate_number, {', '.join(cols)}) "
        f"select {distinct}{corp}, {select} from stg_gbiz where {where}{order}"
    )


def load(dataset: str, zip_path: Path, force: bool = False) -> None:
    spec = SPECS[dataset]
    member, header = _read_header(zip_path)
    insert_sql = _build_insert(spec, header)  # 先に列の存在を検証する
    m = re.search(r"_(\d{8})\.zip$", zip_path.name)
    file_date = date(int(m[1][:4]), int(m[1][4:6]), int(m[1][6:])) if m else None

    with connect() as conn:
        run_id = start_run(conn, f"gbiz_{dataset}", zip_path.name, file_date, force=force)
        if run_id is None:
            print(f"{zip_path.name} は取り込み済みです（--force で再取り込み）")
            return
        try:
            with conn.cursor() as cur:
                t0 = time.time()
                cur.execute(
                    "create temp table stg_gbiz ("
                    + ", ".join(f"c{i} text" for i in range(len(header)))
                    + ") on commit drop"
                )
                with zipfile.ZipFile(zip_path) as z, z.open(member) as raw, cur.copy(
                    "copy stg_gbiz from stdin with (format csv, header true, encoding 'UTF8')"
                ) as cp:
                    head = raw.read(3)
                    cp.write(head[3:] if head == b"\xef\xbb\xbf" else head)
                    while chunk := raw.read(1 << 20):
                        cp.write(chunk)
                n = cur.execute("select count(*) from stg_gbiz").fetchone()[0]
                t1 = time.time()
                ddls = drop_secondary_indexes(cur, spec["table"])
                cur.execute(f"truncate {spec['table']} restart identity")
                cur.execute(insert_sql)
                inserted = cur.rowcount
                recreate_indexes(cur, ddls)
                print(
                    f"{DATASETS[dataset]}: CSV {n:,} 行 → {spec['table']} {inserted:,} 行 "
                    f"(読込 {t1 - t0:.0f}s / 変換 {time.time() - t1:.0f}s)"
                )
            conn.commit()
            finish_run(conn, run_id, inserted)
        except Exception as e:
            conn.rollback()
            finish_run(conn, run_id, 0, "failed", str(e)[:1000])
            raise
        conn.execute(f"analyze {spec['table']}")
        conn.commit()


def sync(datasets: list[str] | None = None, force: bool = False) -> None:
    for name in datasets or list(DATASETS):
        load(name, download(name), force=force)
    if datasets is None or {"Hojokinjoho", "Kihonjoho"} & set(datasets):
        refresh_subsidy_stats()


def refresh_subsidy_stats() -> None:
    """補助金の制度別集計（マテリアライズドビュー）を作り直す。"""
    with connect() as conn:
        conn.execute("refresh materialized view subsidy_program_segments")
        conn.execute("refresh materialized view subsidy_programs")
        conn.commit()
    print("補助金の制度別集計を更新しました")
