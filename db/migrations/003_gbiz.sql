-- gBizINFO（経済産業省）一括ダウンロードの各データ
-- 出典: gBizINFO（https://info.gbiz.go.jp/）。各行の source（出典元）に元の行政機関が入る。
-- どのファイルも全件スナップショットなので、取り込みは毎回「全削除 → 投入」。

-- CSV の値を安全に型変換する補助関数（変換できない値は NULL）
create function safe_numeric(v text) returns numeric
language sql immutable parallel safe as $$
    select case when btrim(v) ~ '^-?[0-9]+(\.[0-9]+)?$' then btrim(v)::numeric end
$$;

create function safe_int(v text) returns integer
language sql immutable parallel safe as $$
    select case when btrim(v) ~ '^-?[0-9]{1,9}(\.0+)?$' then btrim(v)::numeric::integer end
$$;

create function safe_date(v text) returns date
language sql immutable parallel safe as $$
    select case when btrim(v) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' then btrim(v)::date end
$$;

-- ---------------------------------------------------------------
-- 基本情報: 法人番号データに無い項目（代表者・資本金・従業員数・URL など）
-- 補足項目が1つでもある法人だけを保持する
-- ---------------------------------------------------------------
create table gbiz_basic (
    corporate_number      char(13) primary key,
    representative_name   text,
    capital               numeric,       -- 資本金（円）
    employee_count        integer,       -- 従業員数
    employee_count_male   integer,
    employee_count_female integer,
    business_summary      text,          -- 事業概要
    website_url           text,
    founding_year         integer,       -- 創業年
    business_items        text,          -- 事業種目
    established_date      date,          -- 設立年月日
    qualification_grade   text,          -- 全省庁統一資格 資格等級
    qualification_items   text,          -- 全省庁統一資格 営業品目
    field_sources         jsonb,         -- 項目ごとの出典元 {"資本金": "EDINET", ...}
    last_updated          date
);

-- ---------------------------------------------------------------
-- 事業所情報（年金機構の適用事業所）: 社会保険被保険者数の元データ
-- ---------------------------------------------------------------
create table gbiz_offices (
    id                  bigserial primary key,
    corporate_number    char(13) not null,
    office_name         text,
    office_name_kana    text,
    office_address      text,
    office_address_kana text,
    insured_count       integer,         -- 被保険者数
    closed_date         date,            -- 全喪年月日（適用事業所でなくなった日）
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

-- ---------------------------------------------------------------
-- 届出・認定 / 表彰 / 補助金 / 調達: 同じ形のイベント系データ
-- ---------------------------------------------------------------
create table gbiz_certifications (       -- 届出・認定
    id bigserial primary key,
    corporate_number char(13) not null,
    certified_date date,                 -- 証明日
    title text,                          -- 名称
    target text,                         -- 対象
    category text,                       -- 部門
    issuer text,                         -- 発行元
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

create table gbiz_commendations (        -- 表彰
    id bigserial primary key,
    corporate_number char(13) not null,
    certified_date date,
    title text,
    target text,
    category text,
    issuer text,
    note text,
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

create table gbiz_subsidies (            -- 補助金
    id bigserial primary key,
    corporate_number char(13) not null,
    certified_date date,
    title text,
    amount numeric,                      -- 金額（円）
    target text,
    issuer text,
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

create table gbiz_procurements (         -- 調達（受注実績）
    id bigserial primary key,
    corporate_number char(13) not null,
    order_date date,                     -- 受注日
    title text,                          -- 件名
    amount numeric,                      -- 落札価格（円）
    ordering_org text,                   -- 組織名（発注機関）
    note text,
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

-- ---------------------------------------------------------------
-- 特許・意匠・商標
-- ---------------------------------------------------------------
create table gbiz_patents (
    id bigserial primary key,
    corporate_number char(13) not null,
    right_type text,                     -- 特許 / 意匠 / 商標
    registration_number text,
    application_date date,
    fi_code text, fi_label text,         -- 特許: FI 分類
    fterm_theme text,                    -- 特許: Fターム テーマコード
    design_class text, design_class_label text,   -- 意匠: 意匠新分類
    tm_class text, tm_class_label text,  -- 商標: 類
    title text,                          -- 発明の名称 / 意匠に係る物品 / 表示用商標
    document_url text,                   -- 文献固定アドレス
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

-- ---------------------------------------------------------------
-- 財務情報（主に EDINET の有価証券報告書由来）
-- ---------------------------------------------------------------
create table gbiz_financials (
    id bigserial primary key,
    corporate_number char(13) not null,
    accounting_standard text,
    fiscal_period text,                  -- 事業年度（原文）
    period_number text,                  -- 回次
    net_sales numeric,                   -- 売上高
    operating_revenue numeric,           -- 営業収益
    operating_income_revenue numeric,    -- 営業収入
    gross_operating_revenue numeric,     -- 営業総収入
    ordinary_revenue numeric,            -- 経常収益
    net_premiums_written numeric,        -- 正味収入保険料
    ordinary_profit numeric,             -- 経常利益（損失はマイナス）
    net_income numeric,                  -- 当期純利益（損失はマイナス）
    capital numeric,
    net_assets numeric,
    total_assets numeric,
    employee_count integer,
    major_shareholders jsonb,            -- [{"name": ..., "ratio": 0.1437}, ...]
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

-- ---------------------------------------------------------------
-- 職場情報（女性活躍・育休など）
-- ---------------------------------------------------------------
create table gbiz_workplace (
    id bigserial primary key,
    corporate_number char(13) not null,
    tenure_scope text,                   -- 平均継続勤務年数の範囲
    avg_tenure_male numeric,
    avg_tenure_female numeric,
    avg_tenure_regular numeric,          -- 正社員の平均継続勤務年数
    avg_age numeric,
    avg_overtime_hours numeric,          -- 月平均所定外労働時間
    female_ratio_scope text,
    female_worker_ratio numeric,         -- 労働者に占める女性労働者の割合（%）
    female_managers integer,
    managers_total integer,
    female_officers integer,
    officers_total integer,
    childcare_eligible_male integer,
    childcare_eligible_female integer,
    childcare_taken_male integer,
    childcare_taken_female integer,
    key_info text, data_quality text, source text, fetch_frequency text,
    last_fetched date, last_updated date
);

-- 索引（取り込み時はいったん外して最後に作り直す）
create index gbiz_offices_corp         on gbiz_offices (corporate_number);
create index gbiz_certifications_corp  on gbiz_certifications (corporate_number);
create index gbiz_commendations_corp   on gbiz_commendations (corporate_number);
create index gbiz_subsidies_corp       on gbiz_subsidies (corporate_number);
create index gbiz_procurements_corp    on gbiz_procurements (corporate_number);
create index gbiz_patents_corp         on gbiz_patents (corporate_number, right_type);
create index gbiz_financials_corp      on gbiz_financials (corporate_number);
create index gbiz_workplace_corp       on gbiz_workplace (corporate_number);

-- 法人ごとの社会保険被保険者数（現存する適用事業所の合計）
create view corporation_insured as
select corporate_number,
       sum(insured_count) as insured_count,
       count(*)           as office_count,
       max(last_fetched)  as as_of
from gbiz_offices
where closed_date is null
group by corporate_number;

-- 集約ビューを gBizINFO の項目つきで作り直す
drop view company_overview;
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
    b.representative_name,
    b.capital,
    b.employee_count,
    b.established_date,
    b.website_url,
    b.business_summary,
    ins.insured_count,
    e.edinet_code,
    e.securities_code,
    (e.listing_status = '上場') as is_listed,
    e.industry as edinet_industry,
    p.award_count,
    p.award_amount_total,
    p.last_award_date,
    (select count(*) from gbiz_patents x where x.corporate_number = c.corporate_number) as ip_count,
    (select count(*) from gbiz_subsidies x where x.corporate_number = c.corporate_number) as subsidy_count,
    (select count(*) from gbiz_certifications x where x.corporate_number = c.corporate_number) as certification_count,
    (select count(*) from gbiz_commendations x where x.corporate_number = c.corporate_number) as commendation_count
from corporations c
left join code_corporation_kind k on k.code = c.kind
left join gbiz_basic b on b.corporate_number = c.corporate_number
left join lateral (
    select sum(o.insured_count) as insured_count from gbiz_offices o
    where o.corporate_number = c.corporate_number and o.closed_date is null
) ins on true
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
