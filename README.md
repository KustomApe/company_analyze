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
| `uv run etl jgrants` | jGrants の補助金一覧（受付終了分を含む）と、受付中・終了後1年以内の詳細・公募要領を取り込む |
| `uv run etl watch [--days N]` | ウォッチリストの会社に起きた出来事（商号・所在地の変更、閉鎖・合併、開示書類、他社の大量保有報告・公開買付、業績悪化）を表示（`etl daily` の最後にも直近3日分を表示） |
| `uv run etl jgrants-ai [ID...] [--limit N]` | 公募要領（PDF）を Claude（Opus 5.5）で読み、審査項目・加点項目・対象経費・採択のポイントを要約して保存（要 Anthropic API の認証。1件あたり数十〜百数十円） |
| `uv run etl export-fx --stocks <fx_invester の deploy/stocks.json> --out <deploy/corp_events.json>` | fx_invester（株の CFD を paper で動かすボット）に、日本の個別株の公開買付・大量保有報告を JSON で書き出す。fx_invester は他社による公開買付の期間中は新規を見送り、それ以外は通知する（`--codes 7203_JP,...` でも指定できる。既定は直近400日分） |
| `uv run etl jpx-earnings` | JPX の決算発表予定日の一覧（公表中の月の分）を `earnings_schedule` に取り込む（公表中の分しか置かれないので、毎日取り込んで貯める） |
| `uv run etl daily` | 日次更新をまとめて実行（法人番号差分・落札差分・EDINET コード・EDINET 書類一覧と XBRL・jGrants・JPX 決算発表予定日） |

初回は `migrate` → `nta full` → `procurement full` → `edinet codes` → `gbiz` → `edinet docs` → `edinet facts` の順に実行し、以降は `daily` を毎日（少なくとも月1回）実行してください。法人番号の差分は直近40営業日分しか公開されないため、間が空いたら `nta full` からやり直します。gBizINFO は全件スナップショットなので、`gbiz` を週1〜月1回程度実行すれば十分です。

### 環境変数（`.env`）

| 変数 | 内容 |
|---|---|
| `DATABASE_URL` | 接続先（既定 `postgresql:///company_analyze`） |
| `DATA_DIR` | ダウンロードの保存先（既定 `./data`） |
| `GBIZ_API_TOKEN` | gBizINFO のアクセストークン（`etl gbiz` に必要） |
| `EDINET_API_KEY` | EDINET API v2 のキー（`etl edinet docs` / `facts` に必要） |
| `ANTHROPIC_API_KEY` | 公募要領の AI 要約に使う Claude API のキー（`ant auth login` 済みなら不要） |

ダウンロードしたファイルは `data/raw/` に保存されます（git 管理外）。取り込み結果は `ingest_runs` テーブルで確認できます。

## 検索画面（ローカル Web）

```sh
uv run web   # http://127.0.0.1:8000
```

- 会社名（部分一致。2文字以下は前方一致）、法人番号（13桁）、証券コード（4桁）、ひらがな・カタカナの読みで検索できる
- 都道府県・上場企業のみ・閉鎖法人を含む、で絞り込める
- 企業ページ: 基本情報、5期分の業績（連結/個別）、役員と略歴、有報の記載（事業の内容・沿革・関係会社・従業員・大株主）、落札実績、補助金、届出・認定、表彰、特許・意匠・商標、職場情報、事業所、EDINET 提出書類、法人番号の変更履歴
- 補助金を探す（`/subsidies`）: jGrants の補助金を受付状況・利用目的・キーワードで探し、自社（法人番号で選択）の所在地・従業員数・業種と照合する。詳細ページに照合結果、申請までのチェックリスト、公募要領・様式のファイル、gBizINFO の過去の交付実績、採択のコツを表示。企業ページにも「いま申請できそうな補助金」と「同業・同地域の法人がよく受けている補助金」を表示
- 公募要領の AI 要約: 補助金の詳細ページのボタンから作成（保存して次回から再利用）。対象者・対象経費・補助率・日程・審査項目・加点項目・必要書類・この補助金で採択されるためのポイント・注意点を表示
- 企業を比べる（`/compare`）: 最大4社の規模・業績（売上・利益率・自己資本比率・ROE・営業CF・1人あたり売上など）・活動（特許・認定・補助金・官公需）を並べ、各行の最良値を強調。売上高の推移を実額か伸び率（指数）で比較、CSV で保存
- 同業他社: 企業ページに表示。上場企業は同じ業種（東証33業種）で売上高が近い上場企業、非上場は同じ産業分類で従業員数が近い会社（同じ都道府県を優先）
- ウォッチリスト（`/watchlist`）: 企業ページの「＋ ウォッチリストに追加」で登録。国税庁の変更・閉鎖、EDINET の提出書類（他社による大量保有報告・公開買付を含む）、最新の有報から見た業績悪化（減収10%以上・赤字・債務超過・自己資本比率10%未満・営業CFマイナス）を一覧。新着はナビに件数を表示
- 申請ガイド（`/subsidies/guide`）: 申請から受け取りまでの流れ、採択のコツ、よくあるつまずき、相談先
- 構成: FastAPI（`web/server.py`, `web/subsidies.py`）＋ビルド不要の素の HTML/JS（`web/static/`）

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
| `earnings_schedule` | JPX の決算発表予定日（証券コード4桁・決算期末・種別ごと。予定日が変われば新しい方で上書き） |
| `gbiz_workplace` | 職場情報（平均勤続年数・女性管理職・育休など） |
| `edinet_documents` | EDINET の提出書類一覧（有報・臨時報告書・大量保有報告書など全種類） |
| `edinet_facts` / `edinet_elements` | 書類の XBRL の値（テキストブロック以外）と要素名の日本語ラベル |
| `edinet_text_blocks` | 主要なテキストブロック（関係会社の状況・沿革・事業の内容・大株主・従業員・役員の略歴） |
| `edinet_key_metrics` | 書類ごと・5期分の主要指標（売上・経常利益・純利益・総資産・純資産・営業CF・ROE・従業員数など、連結/個別別） |
| `edinet_latest_financials` | 法人ごとの最新期の主要指標（連結優先） |
| `edinet_officers` | 役員一覧（氏名・役職・生年月日・任期・所有株式数） |
| `jgrants_subsidies` | jGrants の補助金（対象地域・業種・従業員数・補助率・上限額・受付期間・本文・公募要領ファイル） |
| `subsidy_program_segments` / `subsidy_programs` | gBizINFO の補助金交付実績を制度名・業種・都道府県ごとに集計したマテリアライズドビュー |
| `watchlist` | ウォッチリスト（法人番号・メモ・最後に見た日時） |
| `jgrants_ai_summaries` | 公募要領の AI 要約（Claude の構造化出力、モデル名・トークン数つき） |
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
- [x] 検索 API / Web 画面の試作（FastAPI + 素の JS、`uv run web`）
- [x] 補助金: 公募要領（PDF）を読み込み、審査項目・加点項目・対象経費を要約して表示する（Claude）
- [ ] 補助金: 受付中の全件をまとめて要約する場合は Message Batches API（半額）に切り替える
- [ ] 補助金: 自治体（都道府県・市区町村）独自の補助金を追加する（jGrants 未掲載分）
- [ ] 本番向け Web 画面（Next.js）と MCP サーバー

## 出典

本データベースには、以下のデータを加工して作成した情報が含まれます。公開・提供する際は各サイトの利用規約に従って出典を表示してください。

- 国税庁法人番号公表サイト（公共データ利用規約 第1.0版）
- gBizINFO（経済産業省）。各レコードの元の出典は `source` 列（年金機構、特許庁、EDINET、各府省など）
- 調達ポータル 落札実績オープンデータ（デジタル庁）
- jGrants（デジタル庁）: 補助金情報
- EDINET（金融庁）: コードリスト、提出書類一覧、XBRL
