"""Command line entry point shared by ``python -m kirimasim_unr`` and the script."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence

from . import __version__
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_INTERRUPTED, EXIT_UNDECIDED, UnrError

PROG = "kirimasim-unr"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(EXIT_INPUT, f"{PROG}: エラー: コマンドラインが正しくありません: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog=PROG,
        description="シミュレーションで未達だったカバレッジ点を分類します。",
    )
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND",
                                     parser_class=_Parser)
    for name, summary in (
        ("scan", "結果ファイルとカバレッジを読み、計画の点を照合・分類します（検証器は起動しません）"),
        ("analyze", "scan の照合に加えて、未達の点の到達例を検証器で探し、元の DUT で再生して確かめます（U1）。"
                    "計画に proof があれば、上流シェルの証明書を独立の検査器で確かめて到達不能を判定します（U2b）"),
    ):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("plan", help="検証計画の JSON ファイル")
        command.add_argument("--out", required=True,
                             help="新しく作る出力ディレクトリ（呼び出した場所から見たパス）")
        if name == "analyze":
            command.add_argument("--informal", metavar="PATH",
                                 help="フォークの追加 CLI kirimasim-formal の実行ファイル（省略時は環境変数 FORK）。"
                                      "同じディレクトリに informal が必要です")
            command.add_argument("--native", metavar="PATH",
                                 help="独自版 kirimasim-formal-native の実行ファイル（省略時は環境変数 NATIVE）")
            command.add_argument("--kirimasim", metavar="PATH",
                                 help="到達例の再生に使う kirimasim の実行ファイル（省略時は環境変数 KIRIMASIM）")
            command.add_argument("--rerun-baseline", action="store_true",
                                 help="元のシミュレーションを同じ引数と種で再実行し、design とカバレッジが"
                                      "一致することを確かめてから解析します（仕様 IN-02.5）。レビュー候補に必要です")
            command.add_argument("--per-bin-hits", action="store_true",
                                 help="同じインスタンスを複数回採取するとき、bin ごとに増分を照合します"
                                      "（試験用。bin_search、--rerun-baseline と採取行の実測が必要です）")
            command.add_argument("--proof-tools", metavar="DIR",
                                 help="証明書の検査器（certifaiger/bin/certifaiger、aiger/aigsim・aigsplit・aigtocnf、"
                                      "kissat/build/kissat）を置いたディレクトリ（省略時は環境変数 PROOF_TOOLS）。"
                                      "計画に proof があるときだけ使います")
            command.add_argument("--regress-out", metavar="DIR",
                                 help="kirimasim-regress の試行の out/。指定すると、出力先に回帰向けの formal.json"
                                      "（kirimasim-regress.formal/1）も書き、トレースのパスを DIR からの相対にします（U1d）。"
                                      "出力先は DIR の下に置きます")
    audit = commands.add_parser("audit", help="人が記入した除外1件を解析と回帰の測定に照合します。除外は適用しません")
    audit.add_argument("current", type=Path, help="現在の analyze の出力ディレクトリ")
    audit.add_argument("--code", type=Path, required=True, help="kirimasim-regress の coverage/code.json")
    audit.add_argument("--exclusion", type=Path, required=True, help="承認済みの除外1行を表す JSON ファイル")
    audit.add_argument("--build", required=True, help="回帰で確認するビルド名")
    return parser


@contextmanager
def _terminate_as_interrupt() -> Iterator[None]:
    """Handle SIGTERM like Ctrl-C while a command runs.

    The checkers run in process groups of their own, so a signal to UNR or to
    its group (``timeout``, a cancelled CI job) does not reach them: UNR has
    to unwind and stop them itself.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def interrupt(number: int, frame: object) -> None:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # A second one must not cut the cleanup short.
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL if previous is None else previous)


def main(argv: Sequence[str] | None = None) -> int:
    with _terminate_as_interrupt():
        return _main(argv)


def _main(argv: Sequence[str] | None) -> int:
    from .analyze import Executables, run_analyze, summary_lines
    from .scan import problem_lines, run_scan

    args_list = list(sys.argv[1:] if argv is None else argv)
    try:
        options = build_parser().parse_args(args_list)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else EXIT_INPUT

    try:
        if options.command == "audit":
            from .review import audit
            result = audit(options.current, options.code, options.exclusion, options.build)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["status"] == "MATCHED" else EXIT_UNDECIDED
        if options.command == "analyze":
            executables = Executables(informal=options.informal, native=options.native,
                                      kirimasim=options.kirimasim, rerun_baseline=options.rerun_baseline,
                                      proof_tools=options.proof_tools, regress_out=options.regress_out,
                                      per_bin_hits=options.per_bin_hits)
            analyzed = run_analyze(options.plan, options.out, args_list, executables)
            print(f"analyze を終えました（終了値 {analyzed.exit_code}）")
            for line in summary_lines(analyzed.report):
                print(line)
            if "proof" in analyzed.report.get("analysis", {}):
                print(f"  レビュー候補 {analyzed.candidates} 件（除外は人がレビューで決めます）")
            elif analyzed.proof_planned:
                print("  レビュー候補 0 件（証明にかける点が残りませんでした）")
            else:
                print("  レビュー候補 0 件（計画に proof がないので、到達不能を判定しません）")
            print(f"  出力: {analyzed.out}")
            return analyzed.exit_code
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
