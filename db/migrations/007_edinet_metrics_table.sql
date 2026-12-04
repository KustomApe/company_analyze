-- 主要指標をビューで毎回計算すると全 XBRL 値を走査して遅いので、書類の取り込み時に計算してテーブルに保存する。
-- edinet_key_metrics_calc（計算用ビュー）→ edinet_key_metrics（保存先テーブル）

drop view company_overview;
drop view edinet_latest_financials;
alter view edinet_key_metrics rename to edinet_key_metrics_calc;

create table edinet_key_metrics (
    doc_id            text not null,
    period_key        text not null,   -- CurrentYear / Prior1Year … Prior4Year
    consolidated      boolean not null,
    net_sales         numeric,
    ordinary_income   numeric,
    profit_before_tax numeric,
    net_income        numeric,
    total_assets      numeric,
    net_assets        numeric,
    operating_cf      numeric,
    capital_stock     numeric,
    equity_ratio      numeric,
    roe               numeric,
    eps               numeric,
    employees         numeric,
    primary key (doc_id, period_key, consolidated)
);
insert into edinet_key_metrics select * from edinet_key_metrics_calc;

-- 法人ごとの最新期の主要指標（連結があれば連結、無ければ個別）
create view edinet_latest_financials as
select distinct on (r.corporate_number)
       r.corporate_number, r.doc_id, r.period_start, r.period_end, r.submitted_at, m.consolidated,
       m.net_sales, m.ordinary_income, m.profit_before_tax, m.net_income, m.total_assets,
       m.net_assets, m.operating_cf, m.capital_stock, m.equity_ratio, m.roe, m.eps, m.employees
from edinet_latest_annual_reports r
join edinet_key_metrics m on m.doc_id = r.doc_id and m.period_key = 'CurrentYear'
order by r.corporate_number, m.consolidated desc;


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
    fin.period_end   as fin_period_end,
    fin.consolidated as fin_consolidated,
    fin.net_sales    as fin_net_sales,
    fin.ordinary_income as fin_ordinary_income,
    fin.net_income   as fin_net_income,
    fin.total_assets as fin_total_assets,
    fin.net_assets   as fin_net_assets,
    fin.employees    as fin_employees,
    p.award_count,
    p.award_amount_total,
    p.last_award_date,
    (select count(*) from gbiz_patents x where x.corporate_number = c.corporate_number) as ip_count,
    (select count(*) from gbiz_subsidies x where x.corporate_number = c.corporate_number) as subsidy_count,
    (select count(*) from gbiz_certifications x where x.corporate_number = c.corporate_number) as certification_count,
    (select count(*) from gbiz_commendations x where x.corporate_number = c.corporate_number) as commendation_count,
    (select count(*) from edinet_documents x where x.corporate_number = c.corporate_number) as edinet_doc_count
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
    select * from edinet_latest_financials lf where lf.corporate_number = c.corporate_number
) fin on true
left join lateral (
    select count(*) as award_count,
           sum(award_amount) as award_amount_total,
           max(award_date) as last_award_date
    from procurement_awards pa where pa.corporate_number = c.corporate_number
) p on true;
