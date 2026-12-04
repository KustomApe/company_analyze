-- jGrants（デジタル庁 補助金電子申請システム）の公開 API から取り込む補助金情報
-- 出典: jGrants（https://www.jgrants-portal.go.jp/）

create table jgrants_subsidies (
    id                         text primary key,           -- jGrants の補助金ID
    name                       text,                       -- 管理番号（S-xxxxxxxx）
    title                      text not null,
    catch_phrase               text,
    detail_html                text,                       -- 本文（HTML。表示時にサニタイズする）
    use_purpose                text,                       -- 利用目的（「/」区切りの複数値）
    industry                   text,                       -- 対象業種（「/」区切り。日本標準産業分類の大分類名）
    target_area_search         text,                       -- 対象地域（「/」区切り。「全国」または都道府県名）
    target_area_detail         text,
    target_number_of_employees text,                       -- 従業員数の制約
    subsidy_rate               text,                       -- 補助率（原文）
    subsidy_max_limit          numeric,                    -- 補助上限額（円。0 は未設定）
    acceptance_start           timestamptz,
    acceptance_end             timestamptz,
    project_end_deadline       timestamptz,
    request_reception_presence text,                       -- jGrants で電子申請を受け付けるか（有/無）
    is_enable_multiple_request boolean,
    institution_name           text,                       -- 実施機関
    front_url                  text,                       -- jGrants の掲載ページ
    files                      jsonb,                      -- [{"kind": "公募要領", "name": ..., "path": ..., "size": ...}]
    listed_at                  timestamptz not null default now(),   -- 一覧で最後に見えた時刻
    detail_fetched_at          timestamptz
);

create index jgrants_subsidies_end on jgrants_subsidies (acceptance_end);
create index jgrants_subsidies_title_trgm on jgrants_subsidies using gin (title gin_trgm_ops);
