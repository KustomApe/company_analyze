-- 主要指標の要素対応を、企業独自の拡張要素にも広げる。
-- 例: トヨタの連結営業収益は jpcrp030000-asr_E02144-000:OperatingRevenuesIFRSKeyFinancialData（企業ごとに名前空間が違う）。
-- element_id が '*:' で始まる行は「名前空間を問わずローカル名で一致」させる。

alter table edinet_metric_elements
    add column local_name text generated always as (split_part(element_id, ':', 2)) stored;
create index edinet_metric_elements_local on edinet_metric_elements (local_name);

insert into edinet_metric_elements (metric, element_id, priority) values
    -- 売上高に相当するもの（業種・会計基準ごとの別名）
    ('net_sales', '*:NetSalesIFRSSummaryOfBusinessResults', 11),
    ('net_sales', '*:OperatingRevenueIFRSSummaryOfBusinessResults', 12),
    ('net_sales', '*:NetSalesAndOperatingRevenueSummaryOfBusinessResults', 13),
    ('net_sales', '*:NetSalesAndOtherOperatingRevenueSummaryOfBusinessResults', 14),
    ('net_sales', '*:NetSalesOrOperatingRevenue1SummaryOfBusinessResults', 15),
    ('net_sales', '*:NetOperatingRevenueSummaryOfBusinessResults', 16),
    ('net_sales', '*:OperatingRevenuesSummaryOfBusinessResults', 17),
    ('net_sales', '*:OperatingRevenueSummaryOfBusinessResults', 18),
    ('net_sales', '*:BusinessRevenueSummaryOfBusinessResults', 19),
    ('net_sales', '*:NetSalesOfCompletedConstructionContractsSummaryOfBusinessResults', 20),
    ('net_sales', '*:NetSalesIFRSKeyFinancialData', 21),
    ('net_sales', '*:RevenueKeyFinancialData', 22),
    ('net_sales', '*:RevenueIFRSKeyFinancialData', 23),
    ('net_sales', '*:OperatingRevenuesIFRSKeyFinancialData', 24),
    ('net_sales', '*:OperatingRevenuesKeyFinancialData', 25),
    ('net_sales', '*:TotalRevenueIFRSKeyFinancialData', 26),
    ('net_sales', '*:BusinessRevenueKeyFinancialData', 27),
    ('net_sales', '*:GrossSalesKeyFinancialData', 28),
    ('net_sales', '*:InsuranceRevenueIFRSKeyFinancialData', 29),
    -- 純資産（IFRS の資本合計）
    ('net_assets', '*:TotalEquityIFRSSummaryOfBusinessResults', 11),
    -- 従業員数（IFRS 企業が独自要素で出しているもの）
    ('employees', '*:NumberOfEmployeesIFRSSummaryOfBusinessResults', 11);

create or replace view edinet_key_metrics_calc as
with f as (
    select f.doc_id,
           regexp_replace(f.context_id, '(Duration|Instant).*$', '') as period_key,
           f.context_id !~ 'NonConsolidatedMember' as consolidated,
           m.metric, m.priority, f.value_numeric
    from edinet_facts f
    join edinet_metric_elements m
      on m.local_name = split_part(f.element_id, ':', 2)
     and (m.element_id = f.element_id or m.element_id like '*:%')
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

-- 保存済みの指標を作り直す
truncate edinet_key_metrics;
insert into edinet_key_metrics select * from edinet_key_metrics_calc;
