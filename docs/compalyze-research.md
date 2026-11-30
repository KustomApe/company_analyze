# Compalyze（compalyze.co.jp）調査メモ — 再現のための技術スタック・データ源・機能

調査日: 2026-11-30
方法: 公開ページの HTML・HTTP ヘッダ・JS/CSS バンドル・robots.txt・sitemap・llms.txt・公開 MCP メタデータ（`/v1/tools`、OAuth discovery）の確認。数ページだけ取得し、大量取得はしていない。
凡例: **[確認]** = ヘッダ・コード・公式記載で確認できた事実 / **[推定]** = 状況証拠からの推測

---

## 1. サービス概要

- 日本の法人約580万社を、**法人番号（13桁）を軸に名寄せ**した企業データベース。
- 入口は2つ。**Web（人向け）** と **MCP / REST API（AI 向け）**。データベースは共通。
- 運営: 株式会社Compalyze（滋賀県草津市、代表 鈴木隆士）。関連サービスとして、登記簿 PDF を取得・保存する「Tōki」を運営。
- 収益モデル: フリーミアム。**「会社解放」枠**（その会社の全タブを月末まで閲覧できる権利）、検索閲覧枠、MCP クレジットを月額プランで売る。

### 料金体系 [確認]

| プラン | 月額(税込) | 会社解放 | 検索閲覧 | MCP | レート制限 | 主な差分 |
|---|---|---|---|---|---|---|
| Free | ¥0 | 3社/月(+初回3) | 100社/月 | 20cr | 20 req/min | 詳細検索は上位20件 |
| Starter | ¥980 | 30 | 3,000 | 200cr | 60 | 比較の PDF/CSV 出力、メンバー10人 |
| Pro | ¥9,800 | 300 | 10,000 | 2,000cr | 120 | 検索 CSV、REST API、登記取得 10cr/件 |
| Growth | ¥49,800 | 1,500 | 50,000 | 10,000cr | 300 | 詳細検索は上位1,500件 |
| Enterprise | 年120万円〜 | 個別 | | | | 請求書払い・契約書 |

- 枠は毎月1日 0:00 JST にリセットし、繰り越さない。決済は **Stripe**（インボイス番号入り）。
- 解放した会社は同じチームの全員が見られる（チームもしくは組織単位の権限）。
- **データ持ち込みで特典**: 登記簿謄本 PDF を1件提出すると解放枠が +2（上限 +20）。ユーザーから集めた PDF でデータセットを拡充する、クラウドソーシング型の仕組み。

---

## 2. 技術スタック

### フロントエンド / Web アプリ
| 項目 | 内容 | 根拠 |
|---|---|---|
| フレームワーク | **Next.js 16.3.x（App Router / RSC）**、バンドラは **Turbopack** | [確認] `x-powered-by: Next.js`、`vary: rsc, next-router-*`、`turbopack-*.js` チャンク、バンドル内の `"16.3.4"` |
| React | React 19.3 系（Next 同梱の canary） | [確認] バンドル内文字列 |
| レンダリング | ISR/PPR 系の事前描画と、`s-maxage=116, stale-while-revalidate=30日` | [確認] `x-nextjs-prerender: 1`、`x-nextjs-cache: HIT` |
| CSS | **Tailwind CSS（v4 系と推定）**。フォントは Web フォントを使わず、システムフォント（Hiragino Sans 等） | [確認] `--font-weight-*` などの CSS 変数 / [推定] v4 |
| UI 部品 | **Radix UI**、**lucide-react**、**framer-motion**（shadcn/ui 構成の可能性が高い） | [確認] バンドル内の文字列 / [推定] shadcn |
| ダークモード | `theme-color` をライトとダークで出し分け | [確認] |
| OG 画像 | `/opengraph-image`、`/company/*/opengraph-image`、`square.png` を動的生成（next/og） | [確認] robots.txt・meta |

### ホスティング / インフラ
| 項目 | 内容 | 根拠 |
|---|---|---|
| Web 実行環境 | **Cloudflare Workers + OpenNext**（`@opennextjs/cloudflare`） | [確認] `x-opennext: 1`、`server: cloudflare`、`cf-placement: local-NRT` |
| CDN / WAF | Cloudflare。会社詳細ページは非ブラウザのアクセスを **403** で弾く（Bot 対策） | [確認] curl で `/company/{番号}` が 403 |
| Bot 対策 | **Cloudflare Turnstile** | [確認] CSP の `challenges.cloudflare.com` |
| DB / Auth / Realtime | **Supabase**（Postgres、Auth、Realtime の wss、Storage） | [確認] CSP の `*.supabase.co` と `wss://` / [推定] Supabase の JS はクライアントバンドルに無いので、ほぼサーバー側から使っている |
| ログイン | Google OAuth（「Google で1分」）。Supabase Auth の Google プロバイダと推定 | [確認] 文言 / [推定] 実装 |
| ファイル保存 | **Google Cloud Storage**（PDF レポートや登記簿 PDF のプレビュー） | [確認] CSP の img-src と frame-src に `storage.googleapis.com` |
| MCP / API サーバー | **Express（Node.js）on Google Cloud Run** | [確認] `x-powered-by: Express`、`server: Google Frontend`、`x-cloud-trace-context` |
| 解析 | GA4 / GTM、Cloudflare Web Analytics | [確認] CSP・gtag |
| セキュリティヘッダ | HSTS、`X-Frame-Options: DENY`、CSP（Report-Only、`/api/csp-report` へ報告）、Permissions-Policy | [確認] |
| ビルド識別 | `x-compalyze-build: <git sha>` | [確認] |
| 外部画像 | `m.media-amazon.com`（関連書籍。Amazon PA-API と推定） | [確認] CSP / [推定] API |

### MCP / API [確認]
- エンドポイント: `https://mcp.compalyze.co.jp/mcp`（Streamable HTTP）。認証は `Authorization: Bearer cpz_...`。
- ChatGPT 向けに **OAuth 2.1**（認可コード + PKCE S256、Dynamic Client Registration `/register`、`/.well-known/oauth-authorization-server`）。
- **REST API**: `https://mcp.compalyze.co.jp/v1`。MCP と同じツール・同じ課金・同じ JSON を返す。`/v1/tools` で一覧を取得できる。
- クレジット制で、レスポンスに `_meta.credits` を付ける。レート制限は**トークンバケット方式**（毎秒回復、瞬間最大は上限の1.2倍）。
- ツール（12個）:
  - 探索: `search_companies`(1cr、最大20件、旧字体・小書き・NFKC の表記揺れを吸収)、`discover_companies`(3cr)、`match_companies`(社名リストを法人番号に名寄せ、100行で1cr)、`search_timeline`
  - 取得: `get_company_events` / `news` / `financials` / `kpis` / `relations` / `officers` / `register`(10cr、Pro 以上。自宅住所は返さず、`redaction` フィールドで明示)
  - 支援: `report_data_issue`
- 設計の工夫: 検索結果に **`data_catalog`**（データ種別ごとの在庫件数）を返す。AI は件数0のデータを取りに行かずに済む。
- `<link rel="alternate" type="application/mcp">` と `/llms.txt` で AI クライアントに MCP の存在を知らせる。

### SEO / クロール制御 [確認]
- sitemap index を企業別に分割（`/sitemap/companies-N.xml`）し、580万ページをインデックスさせる。
- `/company/{番号}` の概要は公開する。`/company/*/`（下位タブ）、`/search/advanced`、`/api/` は Disallow。
- AI クローラは種類ごとに Crawl-delay を設定。Bytespider・Amazonbot・Ahrefs 等はブロック。
- 地域（`/companies/area/{pref}`）・業種（`/industry/{code}`）・知財分野・商標区分・カレンダー日付ごとのページを大量に作る、**プログラマティック SEO**。
- `/journal`（データ分析記事、RSS あり）でコンテンツマーケティング。

---

## 3. データソース（再現の要）

公式記載（llms.txt、免責事項、FAQ）と収録件数から対応付けた。

| データ | 件数 | ソース（推定を含む） | 取得方法・備考 |
|---|---|---|---|
| 法人基本情報 | 580万 | **国税庁 法人番号公表サイト** | 全件ダウンロード（CSV）+ 差分。Web-API はアプリ ID の申請が必要。商号・所在地の**変更履歴**も取れる（「登記履歴 290万」の大半はこれと推定） |
| 社会保険被保険者数（月次） | — | **日本年金機構 厚生年金保険・健康保険 適用事業所検索** | 月次で更新される。前年同月比の機能あり |
| 健康保険組合 | — | 健保組合の一覧（健保連など） | [推定] |
| 決算公告 | 51〜57万 | **官報**（決算公告）+ 電子公告 + **EDINET** | 官報は PDF・画像なので **OCR と LLM による構造化**が必要。EDINET は API v2（XBRL） |
| 減資・解散・組織再編の公告 | — | **官報** | 効力発生日・異議申述期限を抽出 → カレンダー |
| IPO・上場予定 | — | **EDINET**（有価証券届出書・訂正届出書）、取引所の発表 | 公開価格・主幹事・仮条件を項目ごとに出典付きで |
| 登記イベント（設立・増資・本店移転・破産等） | — | 法務局の受付日ベースで約2か月遅れ | [推定] 法人番号の更新、官報（破産）、登記情報提供サービス（有料 ¥331/件〜）、ユーザー提供 PDF の組み合わせ |
| 役員 | 310万 | 登記簿（登記情報提供サービス）+ EDINET（有報の役員の状況） | 登記簿は有料で、自動取得の規約に注意が要る。Compalyze はユーザー提供と Tōki で補完 |
| 知的財産 | 2,900万 | **特許庁**（特許情報標準データ / IIP パテントデータベース / J-PlatPat） | 出願人名と法人の名寄せが難所 |
| 公共調達 | 133〜200万 | **調達ポータル（p-portal）の落札実績オープンデータ**、**gBizINFO**、自治体 | gBizINFO（経産省）には調達・補助金・表彰・届出認定・特許・職場情報が法人番号付きでまとまっていて**最優先候補**（REST API・一括 DL あり） |
| ニュース・PR | 370〜490万 | **PR TIMES**、Yahoo!ニュース、各報道の RSS | 見出しは引用リンクのみで、本文は転載しない。LLM で分類（資金調達・提携・子会社化・不祥事等） |
| 資金調達・投資家 | — | プレスリリースからの LLM 抽出 + 登記の増資（募集株式の発行） | 1株単価 × 発行済株式数から**推定評価額**を出す |
| 関係企業 | 22万 | EDINET（関係会社の状況）、PR、登記 | |
| ネガティブ情報 | 4万 | 各省庁の行政処分公表（国交省ネガティブ情報等検索サイト、厚労省の労基法違反公表、金融庁、公取委 等） | |
| 所属団体 | 15万 | 業界団体の会員名簿 | スクレイピングになる |
| 公式サイト・SNS | 約22万（SNS） | 企業サイトのクロール | ドメイン → 企業の逆引き、favicon 取得 |
| ハローワーク求人 | 約7.7万社 | ハローワークインターネットサービス（求人情報提供 API） | 利用申請が必要 |
| 業種・タグ・事業概要・KPI | — | **LLM による自動生成** | 免責事項に「AI 生成情報」と明記。独自の業種分類（大分類18 + 中分類） |
| 関連書籍 | — | Amazon PA-API | [推定] |

> 注意: Compalyze の利用規約と llms.txt は、**サイトからの自動収集と二次データベース化を禁止**している。さらに「固有の生成文を複製検知に使う」と明言している。再現するときは**同じ一次情報源から自前で取得**し、Compalyze のデータは使わないこと。

---

## 4. 機能一覧（再現スコープ）

**公開（ログイン不要）**
- 企業検索: 社名・フリガナ・法人番号・旧社名・URL/ドメイン。都道府県・市区町村・郵便番号・業種・設立年で絞り込み。「もしかして」で大企業を優先表示し、「上場」「注目」バッジを付ける
- 企業ページの概要（`/company/{法人番号}`）
- 業種・地域・知財分野のランディングページ、企業の動きカレンダー、IPO 予定、ニュース・資金調達フィード、Journal

**会員（解放した会社のみ全タブ）**
- タブ: 決算 / 役員 / 登記変更 / 公共調達 / 知財（出願推移グラフ・共同出願人） / ニュース / KPI（被保険者数の推移、前年同月比） / 関係会社 / 上場情報 / 推定評価額
- 詳細検索（タグ・地域・業種・被保険者数・連絡先の有無で絞り込み、条件の保存、CSV 出力の列を編集できる）
- 特許検索、会社比較（最大5社、PDF/CSV）、会社ウォッチ（メール通知。週次・毎朝・速報）、レポート出力（PDF と AI 用 JSON）
- チームとメンバー招待、API キー発行、登記簿 PDF の提出、フィードバックとデータ訂正依頼、オプトアウト窓口

---

## 5. 再現する場合の推奨スタック

本家とほぼ同じ構成で再現できる。差し替えの候補も併記した。

| レイヤ | 推奨 | 備考 |
|---|---|---|
| Web | Next.js 16（App Router）+ Tailwind v4 + shadcn/ui（Radix）+ lucide + framer-motion | 本家と同じ |
| ホスティング | Cloudflare Workers + OpenNext | 代替は Vercel。ISR と大量ページの配信コストで選ぶ |
| DB | Supabase Postgres | 580万行 + 知財2,900万行。日本語の部分一致には **pg_bigm** か **PGroonga**、読みの正規化には NFKC と異体字の変換表 |
| 検索（任意） | Meilisearch / Typesense / OpenSearch | 名寄せや「もしかして」を高度にするなら |
| Auth | Supabase Auth（Google） | |
| 決済 | Stripe Billing（サブスク + 従量の枠管理は自前 DB） | |
| MCP / API | Node（Express か Hono）+ `@modelcontextprotocol/sdk`（Streamable HTTP）on Cloud Run | API キー（プレフィックス付きハッシュ保存）+ OAuth 2.1（DCR / PKCE）、トークンバケット（Redis / Upstash） |
| バッチ・ETL | Cloud Run Jobs / Cloud Scheduler（または GitHub Actions）+ Python | ソースごとに取り込みジョブを作り、法人番号へ名寄せ |
| OCR・抽出 | 官報 PDF → OCR（Document AI 等）→ LLM で構造化（Claude） | 決算公告・各種公告・PR の分類と抽出 |
| ストレージ | GCS か R2 | PDF レポート、登記簿 PDF |
| Bot 対策 | Cloudflare WAF + Turnstile | |

### 主要テーブル案
`companies`(corporate_number PK) / `company_name_history` / `company_address_history` / `financial_notices` / `officers` / `registrations` / `ip_rights` + `ip_applicants` / `procurements` / `news_articles` + `news_company_links` / `fundings` / `relations` / `negative_events` / `kpi_timeseries` / `tags` / `organizations` / `members` / `unlocks`(org, company, month) / `usage_counters` / `api_keys` / `watchlists`

---

## 6. 難所と優先順位

1. **名寄せ**（社名・出願人・PR 中の社名 → 法人番号）。品質の核心で、表記揺れ・旧社名・同名企業・所在地を突き合わせる必要がある。
2. **官報の構造化**。決算公告の数値を OCR と LLM で抜き出し、検証する。
3. **登記・役員データ**。無料の一括入手経路が無い。有料の取得、ユーザー提供、EDINET で段階的に補う。
4. **大量ページの SEO と配信コスト**（ISR + CDN キャッシュ）。
5. **法務**。役員氏名の個人情報の扱い（オプトアウト窓口・免責事項）、ニュース本文を転載しないこと、各ソースの利用規約の確認。

**MVP の提案**: 法人番号の全件 + gBizINFO + EDINET + 特許庁 + 年金機構の適用事業所 + PR TIMES の RSS で、検索・企業ページ・MCP の `search_companies` / `get_company_profile` まで作る。官報と登記はその後に回す。

---

## 7. 未確認事項

- 会社詳細ページの実際の UI と各タブの項目（curl では 403。Bot 対策は回避していない）。必要なら、ブラウザでログインして目視確認する。
- 社内のジョブ基盤、検索エンジン（Postgres 内で完結しているかどうか）、LLM の種類。
- 登記イベント（増資・減資など）の具体的な取得経路。
