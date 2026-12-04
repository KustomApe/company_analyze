-- Web 検索用: 検索語を corporations.name_normalized と同じ規則で正規化する関数
create function normalize_company_name(v text) returns text
language sql immutable parallel safe as $$
    select lower(regexp_replace(normalize(v, NFKC),
        '(株式会社|有限会社|合同会社|合資会社|合名会社|一般社団法人|一般財団法人|公益社団法人|公益財団法人|特定非営利活動法人|\(株\)|\(有\)|\(同\)|[[:space:]　・])',
        '', 'g'))
$$;

-- 証券コード検索（edinet_filers は小さいが、上場判定の結合に使うので索引を張る）
create index edinet_filers_securities_code on edinet_filers (securities_code);
