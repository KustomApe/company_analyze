-- ウォッチリスト（取引先・気になる会社を登録し、変化を追う）
create table watchlist (
    corporate_number char(13) primary key references corporations (corporate_number) on delete cascade,
    note             text,
    added_at         timestamptz not null default now(),
    last_seen_at     timestamptz not null default now()   -- この時刻より後の出来事を「新着」とする
);

-- 大量保有報告書・公開買付など「この会社について他社が出した書類」を引くため
create index if not exists edinet_documents_corporate_submitted on edinet_documents (corporate_number, submitted_at desc);
