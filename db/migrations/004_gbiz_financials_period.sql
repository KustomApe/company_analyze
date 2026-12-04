-- 財務情報の「回次」は「何期前か」（0 = 最新期、1 = 1期前 … 4 = 4期前）。
-- 有価証券報告書の「主要な経営指標等の推移」の5期分が1社5行で入っている。
alter table gbiz_financials rename column period_number to periods_ago;
alter table gbiz_financials alter column periods_ago type smallint using safe_int(periods_ago);
comment on column gbiz_financials.periods_ago is '何期前か（0 = 最新期）。大株主は最新期の行にだけ入る';
