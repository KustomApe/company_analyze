-- 「A / B / C」形式の複数値を配列にして、絞り込み・自社との突き合わせに使う
create function split_slash_list(v text) returns text[]
language sql immutable parallel safe as $$
    select case when nullif(btrim(v), '') is null then null
                else array(select btrim(x) from regexp_split_to_table(v, '/') x where btrim(x) <> '') end
$$;

alter table jgrants_subsidies
    add column areas      text[] generated always as (split_slash_list(target_area_search)) stored,
    add column industries text[] generated always as (split_slash_list(industry)) stored,
    add column purposes   text[] generated always as (split_slash_list(use_purpose)) stored,
    -- 従業員数の上限・下限（「300名以下」→ max 300、「901名以上」→ min 901、制約なし → どちらも null）
    add column employees_max integer generated always as (
        case when target_number_of_employees ~ '^[0-9]+名以下$' then substring(target_number_of_employees from '^([0-9]+)')::int end) stored,
    add column employees_min integer generated always as (
        case when target_number_of_employees ~ '^[0-9]+名以上$' then substring(target_number_of_employees from '^([0-9]+)')::int end) stored;

create index jgrants_subsidies_areas on jgrants_subsidies using gin (areas);
