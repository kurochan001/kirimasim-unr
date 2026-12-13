"""Command line entry point shared by ``python -m kirimasim_unr`` and the script."""

from __future__ import annotations

import argparse
import sys
import traceback
from typing import Sequence

from . import __version__
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_INTERRUPTED, NotImplementedCommand, UnrError

PROG = "kirimasim-unr"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(EXIT_INPUT, f"{PROG}: エラー: コマンドラインが正しくありません: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog=PROG,
        description="シミュレーションで未達だったカバレッジ点を分類します。U0 では scan だけを実装しています。",
    )
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND",
                                     parser_class=_Parser)
    for name, summary in (
        ("scan", "結果ファイルとカバレッジを読み、計画の点を照合・分類します（検証器は起動しません）"),
        ("analyze", "未実装です（U1a で実装予定）。成功を返しません"),
    ):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("plan", help="検証計画の JSON ファイル")
        command.add_argument("--out", required=True,
                             help="新しく作る出力ディレクトリ（呼び出した場所から見たパス）")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    from .scan import problem_lines, run_scan

    args_list = list(sys.argv[1:] if argv is None else argv)
    try:
        options = build_parser().parse_args(args_list)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else EXIT_INPUT

    try:
        if options.command == "analyze":
            raise NotImplementedCommand(
                "analyze は未実装です（U1a で実装予定）。U0 では scan を使ってください")
        outcome = run_scan(options.plan, options.out, args_list)
    except KeyboardInterrupt:
        print(f"{PROG}: 中断しました。出力先に manifest.json がなければ、その出力は未完成です",
              file=sys.stderr)
        return EXIT_INTERRUPTED
    except UnrError as error:
        print(f"{PROG}: エラー: {error.message}", file=sys.stderr)
        return error.exit_code
    except Exception:
        traceback.print_exc()
        print(f"{PROG}: 内部エラーです", file=sys.stderr)
        return EXIT_FAILURE

    report = outcome.report
    counts = "、".join(f"{name} {n}" for name, n in report["scan_counts"].items())
    for line in problem_lines(outcome.points):
        print(f"{PROG}: {line}", file=sys.stderr)
    print(f"scan を終えました（終了値 {outcome.exit_code}）")
    print(f"  対象 {report['selected']} 点: {counts}")
    print(f"  計画外の測定項目 {report['unselected']} 件、レビュー候補 0 件")
    print(f"  出力: {outcome.out}")
    return outcome.exit_code
