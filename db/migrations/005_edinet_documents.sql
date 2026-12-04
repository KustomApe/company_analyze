-- EDINET API v2: 提出書類一覧と XBRL（CSV 変換版）の値
-- 出典: EDINET（金融庁）

create table code_edinet_doc_type (
    code  text primary key,
    label text not null
);
insert into code_edinet_doc_type values
    ('010', '有価証券通知書'), ('020', '変更通知書（有価証券通知書）'),
    ('030', '有価証券届出書'), ('040', '訂正有価証券届出書'), ('050', '届出の取下げ願い'),
    ('060', '発行登録通知書'), ('070', '変更通知書（発行登録通知書）'), ('080', '発行登録書'),
    ('090', '訂正発行登録書'), ('100', '発行登録追補書類'), ('110', '発行登録取下届出書'),
    ('120', '有価証券報告書'), ('130', '訂正有価証券報告書'), ('135', '確認書'), ('136', '訂正確認書'),
    ('140', '四半期報告書'), ('150', '訂正四半期報告書'), ('160', '半期報告書'), ('170', '訂正半期報告書'),
    ('180', '臨時報告書'), ('190', '訂正臨時報告書'), ('200', '親会社等状況報告書'),
    ('210', '訂正親会社等状況報告書'), ('220', '自己株券買付状況報告書'), ('230', '訂正自己株券買付状況報告書'),
    ('235', '内部統制報告書'), ('236', '訂正内部統制報告書'), ('240', '公開買付届出書'),
    ('250', '訂正公開買付届出書'), ('260', '公開買付撤回届出書'), ('270', '公開買付報告書'),
    ('280', '訂正公開買付報告書'), ('290', '意見表明報告書'), ('300', '訂正意見表明報告書'),
    ('310', '対質問回答報告書'), ('320', '訂正対質問回答報告書'),
    ('330', '別途買付け禁止の特例を受けるための申出書'), ('340', '訂正別途買付け禁止の特例を受けるための申出書'),
    ('350', '大量保有報告書'), ('360', '訂正大量保有報告書'), ('370', '基準日の届出書'), ('380', '変更の届出書');

-- ---------------------------------------------------------------
-- 提出書類一覧（documents.json）
-- ---------------------------------------------------------------
create table edinet_documents (
    doc_id                 text primary key,     -- 書類管理番号（例: S100YETX）
    edinet_code            text,
    sec_code               text,                 -- 証券コード（5桁）
    corporate_number       char(13),             -- JCN
    filer_name             text,
    fund_code              text,
    ordinance_code         text,                 -- 府令コード（010 = 企業内容等の開示に関する内閣府令）
    form_code              text,
    doc_type_code          text,
    period_start           date,
    period_end             date,
    submitted_at           timestamp,            -- 提出日時（JST）
    description            text,
    issuer_edinet_code     text,
    subject_edinet_code    text,                 -- 対象 EDINET コード（公開買付・大量保有など）
    subsidiary_edinet_code text,
    current_report_reason  text,                 -- 臨時報告書の提出事由
    parent_doc_id          text,                 -- 訂正元の書類
    withdrawal_status      text,                 -- 0 = 通常、1 = 取下書、2 = 取り下げられた書類
    doc_info_edit_status   text,
    disclosure_status      text,
    has_xbrl               boolean,
    has_pdf                boolean,
    has_csv                boolean,
    legal_status           text,                 -- 1 = 縦覧中、2 = 延長期間中、0 = 閲覧期間満了
    list_date              date,                 -- この書類を取得した一覧の日付
    loaded_at              timestamptz not null default now()
);
create index edinet_documents_corp on edinet_documents (corporate_number, doc_type_code, submitted_at);
create index edinet_documents_edinet_code on edinet_documents (edinet_code, submitted_at);
create index edinet_documents_type_date on edinet_documents (doc_type_code, submitted_at);
create index edinet_documents_subject on edinet_documents (subject_edinet_code) where subject_edinet_code is not null;

-- ---------------------------------------------------------------
-- XBRL の値（CSV 変換版。テキストブロック以外）
-- ---------------------------------------------------------------
create table edinet_elements (
    element_id text primary key,   -- 例: jppfs_cor:NetSales
    label      text                -- 例: 売上高
);

create table edinet_facts (
    doc_id         text not null,
    element_id     text not null,
    context_id     text not null,   -- 例: CurrentYearDuration / Prior1YearInstant_NonConsolidatedMember
    relative_year  text,            -- 当期 / 前期 / 当期末 …
    consolidation  text,            -- 連結 / 個別 / その他
    period_type    text,            -- 期間 / 時点
    unit           text,            -- JPY / pure / JPYPerShares …
    value_numeric  numeric,
    value_text     text             -- 数値でない値（氏名・日付など）
);
create index edinet_facts_doc on edinet_facts (doc_id);
create index edinet_facts_element on edinet_facts (element_id);

-- 主要なテキストブロック（関係会社・沿革・事業内容・大株主・従業員・役員）
create table edinet_text_blocks (
    doc_id     text not null,
    element_id text not null,
    context_id text not null,
    content    text,
    primary key (doc_id, element_id, context_id)
);

-- ---------------------------------------------------------------
-- 主要指標の要素対応表（会計基準ごとに要素名が違うので、優先順位つきで対応づける）
-- ---------------------------------------------------------------
create table edinet_metric_elements (
    metric     text not null,
    element_id text not null,
    priority   smallint not null,   -- 小さいほど優先
    primary key (metric, element_id)
);
insert into edinet_metric_elements (metric, element_id, priority) values
    ('net_sales', 'jpcrp_cor:NetSalesSummaryOfBusinessResults', 1),
    ('net_sales', 'jpcrp_cor:RevenueIFRSSummaryOfBusinessResults', 2),
    ('net_sales', 'jpcrp_cor:RevenuesUSGAAPSummaryOfBusinessResults', 3),
    ('net_sales', 'jpcrp_cor:OperatingRevenue1SummaryOfBusinessResults', 4),
    ('net_sales', 'jpcrp_cor:OperatingRevenue2SummaryOfBusinessResults', 5),
    ('net_sales', 'jpcrp_cor:GrossOperatingRevenueSummaryOfBusinessResults', 6),
    ('net_sales', 'jpcrp_cor:OrdinaryIncomeSummaryOfBusinessResults', 7),
    ('ordinary_income', 'jpcrp_cor:OrdinaryIncomeLossSummaryOfBusinessResults', 1),
    ('profit_before_tax', 'jpcrp_cor:ProfitLossBeforeTaxIFRSSummaryOfBusinessResults', 1),
    ('profit_before_tax', 'jpcrp_cor:ProfitLossBeforeIncomeTaxesUSGAAPSummaryOfBusinessResults', 2),
    ('net_income', 'jpcrp_cor:ProfitLossAttributableToOwnersOfParentSummaryOfBusinessResults', 1),
    ('net_income', 'jpcrp_cor:ProfitLossAttributableToOwnersOfParentIFRSSummaryOfBusinessResults', 2),
    ('net_income', 'jpcrp_cor:NetIncomeLossAttributableToOwnersOfParentUSGAAPSummaryOfBusinessResults', 3),
    ('net_income', 'jpcrp_cor:NetIncomeLossSummaryOfBusinessResults', 4),
    ('total_assets', 'jpcrp_cor:TotalAssetsSummaryOfBusinessResults', 1),
    ('total_assets', 'jpcrp_cor:TotalAssetsIFRSSummaryOfBusinessResults', 2),
    ('total_assets', 'jpcrp_cor:TotalAssetsUSGAAPSummaryOfBusinessResults', 3),
    ('net_assets', 'jpcrp_cor:NetAssetsSummaryOfBusinessResults', 1),
    ('net_assets', 'jpcrp_cor:EquityAttributableToOwnersOfParentIFRSSummaryOfBusinessResults', 2),
    ('net_assets', 'jpcrp_cor:EquityIncludingPortionAttributableToNonControllingInterestUSGAAPSummaryOfBusinessResults', 3),
    ('operating_cf', 'jpcrp_cor:NetCashProvidedByUsedInOperatingActivitiesSummaryOfBusinessResults', 1),
    ('operating_cf', 'jpcrp_cor:CashFlowsFromUsedInOperatingActivitiesIFRSSummaryOfBusinessResults', 2),
    ('operating_cf', 'jpcrp_cor:CashFlowsFromUsedInOperatingActivitiesUSGAAPSummaryOfBusinessResults', 3),
    ('capital_stock', 'jpcrp_cor:CapitalStockSummaryOfBusinessResults', 1),
    ('equity_ratio', 'jpcrp_cor:EquityToAssetRatioSummaryOfBusinessResults', 1),
    ('equity_ratio', 'jpcrp_cor:RatioOfOwnersEquityToGrossAssetsIFRSSummaryOfBusinessResults', 2),
    ('roe', 'jpcrp_cor:RateOfReturnOnEquitySummaryOfBusinessResults', 1),
    ('roe', 'jpcrp_cor:RateOfReturnOnEquityIFRSSummaryOfBusinessResults', 2),
    ('eps', 'jpcrp_cor:BasicEarningsLossPerShareSummaryOfBusinessResults', 1),
    ('eps', 'jpcrp_cor:BasicEarningsLossPerShareIFRSSummaryOfBusinessResults', 2),
    ('employees', 'jpcrp_cor:NumberOfEmployees', 1);

-- 書類ごと・期ごとの主要指標（5期分の「主要な経営指標等の推移」）
-- period_key: CurrentYear / Prior1Year … Prior4Year、consolidated: 連結か個別か
create view edinet_key_metrics as
with f as (
    select f.doc_id,
           regexp_replace(f.context_id, '(Duration|Instant).*$', '') as period_key,
           f.context_id !~ 'NonConsolidatedMember' as consolidated,
           m.metric, m.priority, f.value_numeric
    from edinet_facts f
    join edinet_metric_elements m on m.element_id = f.element_id
    where f.context_id ~ '^(CurrentYear|Prior[1-4]Year)(Duration|Instant)(_NonConsolidatedMember)?$'
      and f.value_numeric is not null
), best as (
    select distinct on (doc_id, period_key, consolidated, metric) *
    from f order by doc_id, period_key, consolidated, metric, priority
)
select doc_id, period_key, consolidated,
       max(value_numeric) filter (where metric = 'net_sales')         as net_sales,
       max(value_numeric) filter (where metric = 'ordinary_income')   as ordinary_income,
       max(value_numeric) filter (where metric = 'profit_before_tax') as profit_before_tax,
       max(value_numeric) filter (where metric = 'net_income')        as net_income,
       max(value_numeric) filter (where metric = 'total_assets')      as total_assets,
       max(value_numeric) filter (where metric = 'net_assets')        as net_assets,
       max(value_numeric) filter (where metric = 'operating_cf')      as operating_cf,
       max(value_numeric) filter (where metric = 'capital_stock')     as capital_stock,
       max(value_numeric) filter (where metric = 'equity_ratio')      as equity_ratio,
       max(value_numeric) filter (where metric = 'roe')               as roe,
       max(value_numeric) filter (where metric = 'eps')               as eps,
       max(value_numeric) filter (where metric = 'employees')         as employees
from best
group by doc_id, period_key, consolidated;

-- 法人ごとの最新の有価証券報告書（訂正を含めて最新の提出分）
create view edinet_latest_annual_reports as
select distinct on (corporate_number) *
from edinet_documents
where doc_type_code in ('120', '130') and ordinance_code = '010'
  and withdrawal_status = '0' and corporate_number is not null and has_csv
order by corporate_number, period_end desc nulls last, submitted_at desc;

-- 法人ごとの最新期の主要指標（連結があれば連結、無ければ個別）
create view edinet_latest_financials as
select distinct on (r.corporate_number)
       r.corporate_number, r.doc_id, r.period_start, r.period_end, r.submitted_at, m.consolidated,
       m.net_sales, m.ordinary_income, m.profit_before_tax, m.net_income, m.total_assets,
       m.net_assets, m.operating_cf, m.capital_stock, m.equity_ratio, m.roe, m.eps, m.employees
from edinet_latest_annual_reports r
join edinet_key_metrics m on m.doc_id = r.doc_id and m.period_key = 'CurrentYear'
order by r.corporate_number, m.consolidated desc;

-- 役員一覧（有価証券報告書・届出書の「役員の状況」。1人1行）
create view edinet_officers as
select d.corporate_number, d.doc_id, d.doc_type_code, d.submitted_at, f.context_id,
       max(f.value_text) filter (where f.element_id = 'jpcrp_cor:NameInformationAboutDirectorsAndCorporateAuditors') as name,
       max(f.value_text) filter (where f.element_id = 'jpcrp_cor:OfficialTitleOrPositionInformationAboutDirectorsAndCorporateAuditors') as title,
       max(f.value_text) filter (where f.element_id = 'jpcrp_cor:DateOfBirthInformationAboutDirectorsAndCorporateAuditors') as date_of_birth,
       max(f.value_text) filter (where f.element_id = 'jpcrp_cor:TermOfOfficeInformationAboutDirectorsAndCorporateAuditors') as term_of_office,
       max(f.value_numeric) filter (where f.element_id = 'jpcrp_cor:NumberOfSharesHeldOrdinarySharesInformationAboutDirectorsAndCorporateAuditors') as shares_held
from edinet_facts f
join edinet_documents d on d.doc_id = f.doc_id
where f.element_id like 'jpcrp_cor:%InformationAboutDirectorsAndCorporateAuditors'
group by d.corporate_number, d.doc_id, d.doc_type_code, d.submitted_at, f.context_id
-- 合計行（氏名の無いコンテキスト）は除く
having max(f.value_text) filter (where f.element_id = 'jpcrp_cor:NameInformationAboutDirectorsAndCorporateAuditors') is not null;
