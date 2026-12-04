from urllib.parse import urlparse

import psycopg

from .config import DATABASE_URL, MIGRATIONS_DIR


def connect(autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, autocommit=autocommit)


def create_database() -> None:
    """DATABASE_URL のデータベースが無ければ作る。"""
    dbname = urlparse(DATABASE_URL).path.lstrip("/")
    admin_url = DATABASE_URL.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute("select 1 from pg_database where datname = %s", (dbname,)).fetchone()
        if not exists:
            conn.execute(f'create database "{dbname}"')
            print(f"created database {dbname}")


def migrate() -> None:
    """db/migrations/*.sql を番号順に、未適用のものだけ流す。"""
    create_database()
    with connect() as conn:
        conn.execute(
            "create table if not exists schema_migrations ("
            " name text primary key, applied_at timestamptz not null default now())"
        )
        applied = {r[0] for r in conn.execute("select name from schema_migrations")}
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in applied:
                continue
            print(f"applying {path.name}")
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("insert into schema_migrations (name) values (%s)", (path.name,))
        conn.commit()


def start_run(conn, source: str, file_name: str, file_date=None, force: bool = False) -> int | None:
    """取り込みの開始を記録する。同じファイルが取り込み済みなら None を返す。"""
    if force:
        conn.execute(
            "delete from ingest_runs where source=%s and file_name=%s and status='done'",
            (source, file_name),
        )
    done = conn.execute(
        "select 1 from ingest_runs where source=%s and file_name=%s and status='done'",
        (source, file_name),
    ).fetchone()
    if done:
        return None
    run_id = conn.execute(
        "insert into ingest_runs (source, file_name, file_date) values (%s,%s,%s) returning id",
        (source, file_name, file_date),
    ).fetchone()[0]
    conn.commit()
    return run_id


def finish_run(conn, run_id: int, rows: int, status: str = "done", note: str | None = None) -> None:
    conn.execute(
        "update ingest_runs set finished_at=now(), row_count=%s, status=%s, note=%s where id=%s",
        (rows, status, note, run_id),
    )
    conn.commit()


def drop_secondary_indexes(cur, table: str) -> list[str]:
    """主キー以外の索引を外し、作り直すための DDL を返す（大量投入の高速化用）。"""
    rows = cur.execute(
        "select i.indexname, i.indexdef from pg_indexes i "
        "join pg_class c on c.relname = i.indexname join pg_index x on x.indexrelid = c.oid "
        "where i.tablename = %s and not x.indisprimary",
        (table,),
    ).fetchall()
    for name, _ in rows:
        cur.execute(f'drop index "{name}"')
    return [ddl for _, ddl in rows]


def recreate_indexes(cur, ddls: list[str]) -> None:
    cur.execute("set local maintenance_work_mem = '1GB'")
    for ddl in ddls:
        cur.execute(ddl)
