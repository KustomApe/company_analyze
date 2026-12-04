-- 公募要領を Claude で読み込んだ要約（審査項目・加点項目・対象経費・採択のコツなど）
create table jgrants_ai_summaries (
    subsidy_id        text primary key references jgrants_subsidies (id) on delete cascade,
    model             text not null,            -- 実際に応答したモデル（フォールバック時は別モデルになる）
    source_files      jsonb not null,           -- 読み込んだファイル [{"name": ..., "kind": ..., "size": ...}]
    content           jsonb not null,           -- 要約本体（etl/subsidy_ai.py の SCHEMA）
    input_tokens      integer,
    output_tokens     integer,
    source_fetched_at timestamptz,              -- 要約したときの jGrants 詳細の取得日時（再取得で内容が変わったか判定する）
    created_at        timestamptz not null default now()
);
