-- 同業他社の検索用（業種の大分類 × 従業員数）
create index if not exists gbiz_basic_jsic_employees on gbiz_basic (left(business_items, 1), employee_count)
    where business_items is not null;
