import argparse
from pathlib import Path

from . import db, edinet, gbiz, nta, procurement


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

    p_gbiz = sub.add_parser("gbiz", help="gBizINFO 一括ダウンロード（要 GBIZ_API_TOKEN）")
    p_gbiz.add_argument(
        "datasets", nargs="*", choices=[[]] + list(gbiz.DATASETS), metavar="DATASET",
        help="取り込む種類（省略時は全種類）: " + ", ".join(f"{k}={v}" for k, v in gbiz.DATASETS.items()),
    )
    p_gbiz.add_argument("--force", action="store_true", help="取り込み済みでも再取り込みする")

    sub.add_parser("daily", help="日次更新をまとめて実行（法人番号差分・落札差分・EDINET コード）")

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
        edinet.sync_codelist()
    elif args.cmd == "gbiz":
        gbiz.sync(args.datasets or None, force=args.force)
    elif args.cmd == "daily":
        nta.sync_diffs()
        procurement.sync_diff()
        edinet.sync_codelist()


if __name__ == "__main__":
    main()
