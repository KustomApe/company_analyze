-- 公共調達（落札実績）と EDINET 提出者コード
-- 出典: 調達ポータル 落札実績オープンデータ（デジタル庁）、EDINET コードリスト（金融庁）

-- ---------------------------------------------------------------
-- 落札実績: 調達ポータルの年別全件 + 日次差分
-- 1案件に複数の落札者がいることがある（単価契約など）
-- ---------------------------------------------------------------
create table procurement_awards (
    id               bigserial primary key,
    case_id          text not null,          -- 調達案件番号
    title            text not null,          -- 調達案件名称
    award_date       date,                   -- 落札決定日
    award_amount     numeric(18, 2),         -- 落札価格（円。単価契約では単価）
    bid_method_code  text,                   -- 入札方式コード
    ministry_code    text,                   -- 府省コード
    winner_name      text not null,          -- 落札者名
    corporate_number char(13),               -- 落札者の法人番号（無いこともある）
    source_file      text not null,
    loaded_at        timestamptz not null default now()
);
create unique index procurement_awards_key
    on procurement_awards (case_id, coalesce(corporate_number, ''), winner_name);
create index procurement_awards_corp on procurement_awards (corporate_number, award_date);
create index procurement_awards_date on procurement_awards (award_date);
create index procurement_awards_title_trgm on procurement_awards using gin (title gin_trgm_ops);

-- ---------------------------------------------------------------
-- EDINET 提出者（上場企業・有報提出会社など）: 毎回全件入れ替え
-- ---------------------------------------------------------------
create table edinet_filers (
    edinet_code      text primary key,
    filer_type       text,           -- 提出者種別（内国法人・組合 等）
    listing_status   text,           -- 上場区分（上場 / 非上場）
    consolidated     boolean,        -- 連結の有無
    capital_million_yen numeric,     -- 資本金（百万円）
    fiscal_year_end  text,           -- 決算日（例: 3月31日）
    name             text,
    name_en          text,
    name_kana        text,
    address          text,
    industry         text,           -- 提出者業種（東証33業種相当）
    securities_code  text,           -- 証券コード（5桁）
    corporate_number char(13),
    list_date        date,           -- コードリストの基準日
    loaded_at        timestamptz not null default now()
);
create index edinet_filers_corp on edinet_filers (corporate_number);

-- 法人ごとの集約ビュー（検索画面や API の土台）
create view company_overview as
select
    c.corporate_number,
    c.name,
    c.name_kana,
    k.label as kind_label,
    c.address,
    c.post_code,
    c.assignment_date,
    c.close_date,
    e.edinet_code,
    e.securities_code,
    (e.listing_status = '上場') as is_listed,
    e.industry as edinet_industry,
    e.capital_million_yen,
    p.award_count,
    p.award_amount_total,
    p.last_award_date
from corporations c
left join code_corporation_kind k on k.code = c.kind
left join lateral (
    select * from edinet_filers ef where ef.corporate_number = c.corporate_number
    order by (ef.listing_status = '上場') desc limit 1
) e on true
left join lateral (
    select count(*) as award_count,
           sum(award_amount) as award_amount_total,
           max(award_date) as last_award_date
    from procurement_awards pa where pa.corporate_number = c.corporate_number
) p on true;
