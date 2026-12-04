-- gBizINFO の補助金交付実績を「制度名」単位にまとめる（回次・年度・括弧書きを取り除く）
-- 例: 「［第八回］事業再構築補助金（交付申請等）」→「事業再構築補助金」
create function normalize_program_name(v text) returns text
language sql immutable parallel safe as $$
    select nullif(btrim(regexp_replace(regexp_replace(normalize(coalesce(v, ''), NFKC),
        '(\[[^]]*\]|【[^】]*】|\([^)]*\)|「|」|(令和|平成)[0-9元]+年度|第[0-9一二三四五六七八九十]+(回|次)(締切|公募)?|[_＿].*$)', '', 'g'),
        '[[:space:]]+', ' ', 'g')), '')
$$;

-- 制度 × 業種（日本標準産業分類の大分類コード）× 都道府県 ごとの交付先法人数
create materialized view subsidy_program_segments as
select normalize_program_name(s.title)          as program,
       left(b.business_items, 1)                as jsic,
       c.prefecture_code,
       count(distinct s.corporate_number)       as corps,
       sum(s.amount)                            as amount_total,
       max(s.certified_date)                    as last_date
from gbiz_subsidies s
join corporations c using (corporate_number)
left join gbiz_basic b using (corporate_number)
where normalize_program_name(s.title) is not null
group by 1, 2, 3;

create index subsidy_program_segments_seg on subsidy_program_segments (jsic, prefecture_code);

-- 制度ごとの合計（jGrants の補助金と名前で突き合わせる用）
create materialized view subsidy_programs as
select program, sum(corps)::bigint as corps, sum(amount_total) as amount_total, max(last_date) as last_date
from subsidy_program_segments
group by program;

create index subsidy_programs_trgm on subsidy_programs using gin (program gin_trgm_ops);
