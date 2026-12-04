-- 集約ビューに EDINET の最新期の主要指標と提出書類の件数を追加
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
