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
| `uv run etl edinet docs [--since 日付]` | EDINET の提出書類一覧を日ごとに取得する（要 `EDINET_API_KEY`。初回は365日前から、以降は前回の続き） |
| `uv run etl edinet facts [--types 120,130,030,040]` | 有報・訂正有報・届出書・訂正届出書の XBRL（CSV 版）を取り込み、主要指標・役員・関係会社などを作る（未取り込みの書類だけ。1書類1〜2秒） |
| `uv run etl gbiz [種類...]` | gBizINFO の一括ダウンロードを取り込む（要 `GBIZ_API_TOKEN`。省略時は全9種類、全件入れ替え。ダウンロード約2分 + 取り込み約5分） |
| `uv run etl daily` | 日次更新をまとめて実行（法人番号差分・落札差分・EDINET コード・EDINET 書類一覧と XBRL） |

初回は `migrate` → `nta full` → `procurement full` → `edinet codes` → `gbiz` → `edinet docs` → `edinet facts` の順に実行し、以降は `daily` を毎日（少なくとも月1回）実行してください。法人番号の差分は直近40営業日分しか公開されないため、間が空いたら `nta full` からやり直します。gBizINFO は全件スナップショットなので、`gbiz` を週1〜月1回程度実行すれば十分です。

### 環境変数（`.env`）

| 変数 | 内容 |
|---|---|
| `DATABASE_URL` | 接続先（既定 `postgresql:///company_analyze`） |
| `DATA_DIR` | ダウンロードの保存先（既定 `./data`） |
| `GBIZ_API_TOKEN` | gBizINFO のアクセストークン（`etl gbiz` に必要） |
| `EDINET_API_KEY` | EDINET API v2 のキー（`etl edinet docs` / `facts` に必要） |

ダウンロードしたファイルは `data/raw/` に保存されます（git 管理外）。取り込み結果は `ingest_runs` テーブルで確認できます。

## テーブル

| テーブル | 内容 |
|---|---|
| `corporations` | 法人の最新状態（法人番号が主キー）。`name_normalized`（NFKC + 法人格除去）に trigram 索引 |
| `corporation_changes` | 差分データの全レコード（商号・所在地の変更、閉鎖などの履歴） |
| `active_corporations` | 存続中の法人のビュー |
| `procurement_awards` | 国の機関の落札実績（案件・落札日・金額・落札者の法人番号） |
| `edinet_filers` | EDINET 提出者（上場区分・証券コード・業種・資本金） |
| `gbiz_basic` | 代表者・資本金・従業員数・事業概要・URL・設立年月日など（補足項目がある法人のみ） |
| `gbiz_offices` | 年金機構の適用事業所（事業所ごとの社会保険被保険者数） |
| `corporation_insured` | 法人ごとの社会保険被保険者数（現存事業所の合計） |
| `gbiz_certifications` / `gbiz_commendations` / `gbiz_subsidies` / `gbiz_procurements` | 届出・認定 / 表彰 / 補助金 / 調達（受注実績） |
| `gbiz_patents` | 特許・意匠・商標（分類・出願日・名称） |
| `gbiz_financials` | 財務（有価証券報告書の5期分。`periods_ago` = 何期前か） |
| `gbiz_workplace` | 職場情報（平均勤続年数・女性管理職・育休など） |
| `edinet_documents` | EDINET の提出書類一覧（有報・臨時報告書・大量保有報告書など全種類） |
| `edinet_facts` / `edinet_elements` | 書類の XBRL の値（テキストブロック以外）と要素名の日本語ラベル |
| `edinet_text_blocks` | 主要なテキストブロック（関係会社の状況・沿革・事業の内容・大株主・従業員・役員の略歴） |
| `edinet_key_metrics` | 書類ごと・5期分の主要指標（売上・経常利益・純利益・総資産・純資産・営業CF・ROE・従業員数など、連結/個別別） |
| `edinet_latest_financials` | 法人ごとの最新期の主要指標（連結優先） |
| `edinet_officers` | 役員一覧（氏名・役職・生年月日・任期・所有株式数） |
| `company_overview` | 法人ごとの集約ビュー（基本情報 + gBizINFO + 上場情報 + EDINET 最新期の指標 + 落札実績・知財・補助金などの件数） |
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
- [x] **gBizINFO アクセストークンを取得する** → `.env` に `GBIZ_API_TOKEN` を設定
- [x] **gBizINFO の取り込み**（`etl gbiz`）: 基本 / 事業所 / 届出・認定 / 表彰 / 補助金 / 調達 / 特許 / 財務 / 職場情報
- [ ] gBizINFO の「法人情報（一括）」「決算情報」（zip 形式）の中身を調べ、必要なら取り込む
- [x] **EDINET API キーを取得する** → `.env` に `EDINET_API_KEY` を設定
- [x] **EDINET 書類の取り込み**（`etl edinet docs` / `facts`）: 有報・届出書の XBRL、主要指標5期分、役員、関係会社などのテキスト
- [ ] 関係会社の状況（テキストブロックの HTML 表）を解析して、親子・関連会社を法人番号に名寄せする
- [ ] 大量保有報告書・臨時報告書・公開買付届出書から、株主異動や組織再編のイベントを作る
- [ ] EDINET の書類一覧を10年分（API で取得できる範囲）までさかのぼる

### 登録不要で追加できるデータ
- [x] 社会保険被保険者数（gBizINFO の事業所情報に年金機構データが含まれていた）
- [ ] 特許庁データの補完（gBizINFO の特許情報は年次更新。より新しい・詳細なデータが要るなら特許情報標準データ / IIP パテントデータベース）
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
- gBizINFO（経済産業省）。各レコードの元の出典は `source` 列（年金機構、特許庁、EDINET、各府省など）
- 調達ポータル 落札実績オープンデータ（デジタル庁）
- EDINET（金融庁）: コードリスト、提出書類一覧、XBRL
