# company_analyze

日本企業データベースをローカルで構築するための ETL です。調査メモは [docs/compalyze-research.md](docs/compalyze-research.md) にあります。

## 前提

- PostgreSQL 16 以上（Homebrew の `postgresql@18` で動作確認）。`pg_trgm` 拡張を使います。
- [uv](https://docs.astral.sh/uv/)
- ディスク: 生データ約 0.3GB、DB 約 3〜4GB

## セットアップ

```bash
cp .env.example .env        # DATABASE_URL を必要に応じて変更
uv sync
uv run etl migrate          # DB 作成とスキーマ適用
```

## データ取り込み

| コマンド | 内容 |
|---|---|
| `uv run etl nta full` | 国税庁の法人番号「全件データ」（前月末時点・全国）をダウンロードし、`corporations` に取り込む |
| `uv run etl nta full --file <zip>` | ダウンロード済みの zip を取り込む（`--force` で再取り込み） |
| `uv run etl nta diff` | 全件データ以降の日次差分をダウンロードし、`corporation_changes` に履歴を追記、`corporations` を最新化する |
| `uv run etl procurement full` | 調達ポータルの落札実績（2013年〜の年別全件）を取り込む（約1分） |
| `uv run etl procurement diff` | 落札実績の日次差分（公開中のもの）を取り込む |
| `uv run etl edinet codes` | EDINET コードリスト（上場区分・証券コード・業種）を全件入れ替えで取り込む |
| `uv run etl daily` | 日次更新をまとめて実行（法人番号差分・落札差分・EDINET コード） |

初回は `migrate` → `nta full` → `procurement full` → `edinet codes` の順に実行し、以降は `daily` を毎日（少なくとも月1回）実行してください。法人番号の差分は直近40営業日分しか公開されないため、間が空いたら `nta full` からやり直します。

ダウンロードしたファイルは `data/raw/` に保存されます（git 管理外）。取り込み結果は `ingest_runs` テーブルで確認できます。

## テーブル

| テーブル | 内容 |
|---|---|
| `corporations` | 法人の最新状態（法人番号が主キー）。`name_normalized`（NFKC + 法人格除去）に trigram 索引 |
| `corporation_changes` | 差分データの全レコード（商号・所在地の変更、閉鎖などの履歴） |
| `active_corporations` | 存続中の法人のビュー |
| `procurement_awards` | 国の機関の落札実績（案件・落札日・金額・落札者の法人番号） |
| `edinet_filers` | EDINET 提出者（上場区分・証券コード・業種・資本金） |
| `company_overview` | 法人ごとの集約ビュー（基本情報 + 上場情報 + 落札実績の件数・総額） |
| `code_*` | 法人種別・処理区分・閉鎖事由のコード表 |
| `ingest_runs` | 取り込みの実行ログ |

### クエリ例

```sql
-- 社名のあいまい検索
select corporate_number, name, address
from active_corporations
where name_normalized like '%' || lower(normalize('トヨタ', NFKC)) || '%'
limit 20;

-- 都道府県・法人種別ごとの件数
select prefecture_name, kind_label, count(*)
from active_corporations group by 1, 2 order by 3 desc limit 20;

-- 企業の概要（上場情報・落札実績つき）
select * from company_overview where corporate_number = '1180301018771';
```

## やること（TODO）

### 要アカウント登録（無料）
- [ ] **gBizINFO アクセストークンを取得する**（gBizINFO「APIの利用」ページから申請）→ `.env` に `GBIZ_API_TOKEN` を設定
- [ ] **gBizINFO の取り込み**（`etl gbiz`）: 届出・認定 / 表彰 / 補助金 / 特許 / 財務 / 職場情報（一括ダウンロード、法人番号付き）
- [ ] **EDINET API キーを取得する**（EDINET API 利用登録、多要素認証あり）→ `.env` に `EDINET_API_KEY` を設定
- [ ] **EDINET 書類の取り込み**（`etl edinet docs`）: 有価証券報告書の財務（XBRL）・役員・関係会社、有価証券届出書（IPO）

### 登録不要で追加できるデータ
- [ ] 年金機構 適用事業所データ（社会保険被保険者数 = 従業員規模の目安）の取得方法を調査する
- [ ] 特許庁データ（特許・商標・意匠）の取得方法を調査する（特許情報標準データ / IIP パテントデータベース）
- [ ] 行政処分（ネガティブ情報）: 国交省ネガティブ情報等検索サイト、厚労省の労基法違反公表など
- [ ] ニュース・プレスリリース（PR TIMES 等の RSS）を取り込み、本文中の社名を法人番号に名寄せする

### 基盤・品質
- [ ] 調達データの府省コード・入札方式コードのコード表を整備する
- [ ] 社名検索の精度向上（旧社名・異体字・カナ検索、「もしかして」候補）
- [ ] `etl daily` の定期実行（launchd / cron）と失敗時の通知
- [ ] 検索 API / Web 画面（Next.js）と MCP サーバーの試作

## 出典

本データベースには、以下のデータを加工して作成した情報が含まれます。公開・提供する際は各サイトの利用規約に従って出典を表示してください。

- 国税庁法人番号公表サイト（公共データ利用規約 第1.0版）
- 調達ポータル 落札実績オープンデータ（デジタル庁）
- EDINET コードリスト（金融庁）
