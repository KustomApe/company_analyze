-- 決算発表予定日（JPX が公表する「決算発表予定会社の一覧」）。
-- JPX は公表中の一覧しか出さないので、取り込んだ分をここに貯めて履歴にする（予定日が変われば新しい方で上書き）。
create table earnings_schedule (
    securities_code  text not null,           -- 4 桁（英字を含むことがある。例 130A）
    fiscal_year_end  date not null,           -- 決算期末（その期の本決算の期末）
    period           text not null,           -- 第１四半期・第２四半期・第３四半期・本決算 など（JPX の表記のまま）
    announce_date    date not null,           -- 決算発表予定日
    name             text,
    industry         text,
    market_segment   text,
    as_of            date,                    -- JPX の一覧の「現在」の日付
    source_file      text,
    loaded_at        timestamptz not null default now(),
    primary key (securities_code, fiscal_year_end, period)
);
create index earnings_schedule_date on earnings_schedule (announce_date);
