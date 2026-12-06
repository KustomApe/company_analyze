import argparse
from datetime import date
from pathlib import Path

from . import db, edinet, gbiz, jgrants, nta, procurement


EDINET_FACT_TYPES = ["120", "130", "030", "040"]


def main() -> None:
    p = argparse.ArgumentParser(prog="etl", description="企業データベースのローカル ETL")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("migrate", help="DB を作成し、未適用のマイグレーションを流す")

    p_nta = sub.add_parser("nta", help="国税庁 法人番号データ")
    nta_sub = p_nta.add_subparsers(dest="nta_cmd", required=True)
    p_full = nta_sub.add_parser("full", help="全件データをダウンロードして取り込む")
    p_full.add_argument("--file", type=Path, help="ダウンロード済み zip を指定（省略時はダウンロード）")
    p_full.add_argument("--force", action="store_true", help="取り込み済みでも再取り込みする")
    nta_sub.add_parser("diff", help="全件データ以降の日次差分をダウンロードして適用する")

    p_proc = sub.add_parser("procurement", help="調達ポータル 落札実績")
    proc_sub = p_proc.add_subparsers(dest="proc_cmd", required=True)
    proc_sub.add_parser("full", help="年別全件（2013年〜）を取り込む")
    proc_sub.add_parser("diff", help="公開中の日次差分を取り込む")

    p_ed = sub.add_parser("edinet", help="EDINET")
    ed_sub = p_ed.add_subparsers(dest="ed_cmd", required=True)
    ed_sub.add_parser("codes", help="EDINET コードリスト（上場区分・証券コード）を取り込む")
    p_docs = ed_sub.add_parser("docs", help="提出書類一覧を取得する（要 EDINET_API_KEY）")
    p_docs.add_argument("--since", type=date.fromisoformat, help="開始日（省略時は前回の続き、初回は365日前）")
    p_docs.add_argument("--until", type=date.fromisoformat, help="終了日（省略時は今日）")
    p_facts = ed_sub.add_parser("facts", help="書類の XBRL（CSV 版）を取り込む（要 EDINET_API_KEY）")
    p_facts.add_argument(
        "--types", default=",".join(EDINET_FACT_TYPES),
        help="書類種別コード（既定: 120 有報, 130 訂正有報, 030 届出書, 040 訂正届出書）",
    )
    p_facts.add_argument("--since", type=date.fromisoformat, help="この日以降に提出された書類だけ")
    p_facts.add_argument("--limit", type=int, help="最大件数（お試し用）")

    p_gbiz = sub.add_parser("gbiz", help="gBizINFO 一括ダウンロード（要 GBIZ_API_TOKEN）")
    p_gbiz.add_argument(
        "datasets", nargs="*", choices=[[]] + list(gbiz.DATASETS), metavar="DATASET",
        help="取り込む種類（省略時は全種類）: " + ", ".join(f"{k}={v}" for k, v in gbiz.DATASETS.items()),
    )
    p_gbiz.add_argument("--force", action="store_true", help="取り込み済みでも再取り込みする")

    p_jg = sub.add_parser("jgrants", help="jGrants 補助金情報（一覧と、受付中・直近1年の詳細）")
    p_jg.add_argument("--days-back", type=int, default=365, help="受付終了から何日前までの詳細を取るか")
    p_jg.add_argument("--limit", type=int, help="詳細を取る件数の上限（試験用）")

    p_ai = sub.add_parser("jgrants-ai", help="公募要領を Claude で要約する（要 ANTHROPIC_API_KEY。1件あたり数十〜百円程度かかる）")
    p_ai.add_argument("ids", nargs="*", help="要約する補助金ID（省略時は受付中で未要約のものを締切順に）")
    p_ai.add_argument("--limit", type=int, default=5, help="ID 省略時に要約する件数（既定 5）")
    p_ai.add_argument("--include-closed", action="store_true", help="受付終了分も対象にする")

    p_w = sub.add_parser("watch", help="ウォッチリストの会社に起きた出来事（変更・開示・業績悪化）を表示する")
    p_w.add_argument("--days", type=int, default=7, help="さかのぼる日数（既定 7）")

    p_fx = sub.add_parser("export-fx", help="fx_invester に渡す、株の銘柄の公開買付・大量保有報告の JSON を書き出す")
    p_fx.add_argument("--stocks", type=Path, help="fx_invester の deploy/stocks.json（日本の個別株を拾う）")
    p_fx.add_argument("--codes", help="銘柄コードをカンマ区切りで（例: 7203_JP,6758_JP）。--stocks と併用可")
    p_fx.add_argument("--out", type=Path, required=True, help="書き出し先（fx_invester の deploy/corp_events.json）")
    p_fx.add_argument("--days", type=int, default=400, help="さかのぼる日数（既定 400）")
    p_fx.add_argument("--earnings-out", type=Path,
                      help="fx_invester の deploy/earnings.json。日本株の行を JPX の決算発表予定日で書き直す（ほかの行は残す）")

    sub.add_parser("jpx-earnings", help="JPX の決算発表予定日の一覧を取り込む")

    sub.add_parser("daily", help="日次更新をまとめて実行（法人番号差分・落札差分・EDINET・jGrants）")

    args = p.parse_args()
    if args.cmd == "migrate":
        db.migrate()
    elif args.cmd == "nta":
        if args.nta_cmd == "full":
            path = args.file or nta.download_full()
            nta.load_full(path, force=args.force)
        elif args.nta_cmd == "diff":
            nta.sync_diffs()
    elif args.cmd == "procurement":
        procurement.sync_full() if args.proc_cmd == "full" else procurement.sync_diff()
    elif args.cmd == "edinet":
        if args.ed_cmd == "codes":
            edinet.sync_codelist()
        elif args.ed_cmd == "docs":
            edinet.sync_documents(args.since, args.until)
        elif args.ed_cmd == "facts":
            edinet.sync_facts(args.types.split(","), args.since, args.limit)
    elif args.cmd == "gbiz":
        gbiz.sync(args.datasets or None, force=args.force)
    elif args.cmd == "jgrants":
        jgrants.sync(days_back=args.days_back, limit=args.limit)
    elif args.cmd == "jgrants-ai":
        from . import subsidy_ai

        subsidy_ai.summarize_many(args.ids or None, limit=args.limit, open_only=not args.include_closed)
    elif args.cmd == "watch":
        from . import watchlist

        watchlist.digest(args.days)
    elif args.cmd == "jpx-earnings":
        from . import jpx

        jpx.sync()
    elif args.cmd == "export-fx":
        from . import export_fx

        codes = export_fx.codes_from_stocks(args.stocks) if args.stocks else []
        codes += [c.strip() for c in (args.codes or "").split(",") if c.strip() and c.strip() not in codes]
        if not codes:
            p.error("export-fx: --stocks か --codes で銘柄を指定してください")
        export_fx.export(args.out, codes, args.days, args.earnings_out)
    elif args.cmd == "daily":
        nta.sync_diffs()
        procurement.sync_diff()
        edinet.sync_codelist()
        edinet.sync_documents()
        edinet.sync_facts(EDINET_FACT_TYPES)
        jgrants.sync()
        from . import jpx, watchlist

        jpx.sync()

        print()
        watchlist.digest(days=3)


if __name__ == "__main__":
    main()
