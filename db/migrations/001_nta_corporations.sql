-- 国税庁 法人番号公表サイトのデータを格納する基本スキーマ
-- 出典: 国税庁法人番号公表サイト（公共データ利用規約 第1.0版 / PDL1.0 に基づき利用。出典表示が必要）

create extension if not exists pg_trgm;

-- ---------------------------------------------------------------
-- コード表
-- ---------------------------------------------------------------
create table code_corporation_kind (
    code  text primary key,
    label text not null
);
insert into code_corporation_kind values
    ('101', '国の機関'),
    ('201', '地方公共団体'),
    ('301', '株式会社'),
    ('302', '有限会社'),
    ('303', '合名会社'),
    ('304', '合資会社'),
    ('305', '合同会社'),
    ('399', 'その他の設立登記法人'),
    ('401', '外国会社等'),
    ('499', 'その他');

create table code_nta_process (
    code  text primary key,
    label text not null
);
insert into code_nta_process values
    ('01', '新規'),
    ('11', '商号又は名称の変更'),
    ('12', '国内所在地の変更'),
    ('13', '国外所在地の変更'),
    ('21', '登記記録の閉鎖等'),
    ('22', '登記記録の復活等'),
    ('71', '吸収合併'),
    ('72', '吸収合併無効'),
    ('81', '商号の登記の抹消'),
    ('99', '削除');

create table code_close_cause (
    code  text primary key,
    label text not null
);
insert into code_close_cause values
    ('01', '清算の結了等'),
    ('11', '合併による解散等'),
    ('21', '登記官による閉鎖'),
    ('31', 'その他の清算の結了等');

-- ---------------------------------------------------------------
-- 法人（最新状態）: 全件データ + 差分データで常に最新に保つ
-- ---------------------------------------------------------------
create table corporations (
    corporate_number           char(13) primary key,
    name                       text not null,
    name_kana                  text,
    name_en                    text,
    kind                       text references code_corporation_kind(code),
    prefecture_code            char(2),
    city_code                  char(3),
    prefecture_name            text,
    city_name                  text,
    street_number              text,
    post_code                  char(7),
    address_outside            text,
    en_prefecture_name         text,
    en_city_name               text,
    en_address_outside         text,
    close_date                 date,
    close_cause                text references code_close_cause(code),
    successor_corporate_number char(13),
    change_cause               text,
    assignment_date            date,           -- 法人番号指定年月日
    update_date                date,           -- 国税庁側の更新年月日
    change_date                date,           -- 事由の発生日
    last_process               text references code_nta_process(code),
    excluded_from_search       boolean not null default false, -- 検索対象除外
    is_deleted                 boolean not null default false, -- 処理区分 99
    -- 検索用: NFKC 正規化 + 法人格と空白を除いた名称
    name_normalized text generated always as (
        lower(regexp_replace(
            normalize(name, NFKC),
            '(株式会社|有限会社|合同会社|合資会社|合名会社|一般社団法人|一般財団法人|公益社団法人|公益財団法人|特定非営利活動法人|\(株\)|\(有\)|\(同\)|[[:space:]　・])',
            '', 'g'))
    ) stored,
    address text generated always as (
        coalesce(prefecture_name, '') || coalesce(city_name, '') || coalesce(street_number, '')
    ) stored,
    loaded_at timestamptz not null default now()
);

create index corporations_name_trgm      on corporations using gin (name_normalized gin_trgm_ops);
create index corporations_kana_trgm      on corporations using gin (name_kana gin_trgm_ops);
create index corporations_area           on corporations (prefecture_code, city_code);
create index corporations_post_code      on corporations (post_code);
create index corporations_kind           on corporations (kind);
create index corporations_assignment     on corporations (assignment_date);
create index corporations_close_date     on corporations (close_date);

-- ---------------------------------------------------------------
-- 変更履歴: 差分データの各レコードをそのまま保持（商号・所在地の変更履歴になる）
-- ---------------------------------------------------------------
create table corporation_changes (
    id                         bigserial primary key,
    source_file                text not null,
    sequence_number            bigint not null,
    corporate_number           char(13) not null,
    process                    text references code_nta_process(code),
    is_correction              boolean not null,
    update_date                date,
    change_date                date,
    name                       text,
    name_kana                  text,
    kind                       text,
    prefecture_code            char(2),
    city_code                  char(3),
    prefecture_name            text,
    city_name                  text,
    street_number              text,
    post_code                  char(7),
    address_outside            text,
    close_date                 date,
    close_cause                text,
    successor_corporate_number char(13),
    change_cause               text,
    is_latest                  boolean,
    unique (source_file, sequence_number)
);
create index corporation_changes_number on corporation_changes (corporate_number, update_date);
create index corporation_changes_date   on corporation_changes (update_date, process);

-- ---------------------------------------------------------------
-- 取り込み実行ログ
-- ---------------------------------------------------------------
create table ingest_runs (
    id          bigserial primary key,
    source      text not null,          -- 'nta_full' / 'nta_diff' など
    file_name   text not null,
    file_date   date,
    started_at  timestamptz not null default now(),
    finished_at timestamptz,
    row_count   bigint,
    status      text not null default 'running',  -- running / done / failed
    note        text
);
create unique index ingest_runs_done_file on ingest_runs (source, file_name) where status = 'done';

-- 便利ビュー: 存続中の法人
create view active_corporations as
select c.*, k.label as kind_label
from corporations c
left join code_corporation_kind k on k.code = c.kind
where c.close_date is null and not c.is_deleted;
