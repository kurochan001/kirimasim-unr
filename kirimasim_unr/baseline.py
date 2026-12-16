"""Running the original simulation again to confirm the inputs (spec IN-02.5, test B15).

The result file holds no hash of the sources, so a changed DUT or testbench
after the run cannot be seen from the files alone. The baseline re-run
repeats the recorded command line, seed included, with only ``--coverage``
and ``--result`` sent to a new place, and requires the same design and the
same coverage as the files the plan names.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import procs
from .errors import InputError, UnrError
from .jsonutil import JsonError, load_json_strict

BASELINE_TIMEOUT_S = 600
# U3: the code part as well; a run without --code-coverage has none on either side.
COMPARED = ("design", "instances", "points", "unmeasured", "directives", "code")


@dataclass
class Baseline:
    directory: Path  # A temporary directory until it is moved into the output.
    record: dict[str, Any]


def _fail(message: str) -> InputError:
    return InputError("基準再実行", None, message)


def rerun(simulator: Path, args: tuple[str, ...], cwd: Path | None, seed: int,
          coverage: dict[str, Any], wave_scope: str | None = None) -> Baseline:
    """Repeat the run; raise InputError (exit 2) when it does not reproduce the inputs.

    With ``wave_scope`` (the DUT instance), the run also writes ``wave.vcd`` of
    that scope, for checking proven invariants against the simulated states.
    A waveform does not change the coverage; the comparison below still holds.
    """
    work = Path(tempfile.mkdtemp(prefix="kirimasim-unr-baseline-"))
    try:
        new_args = []
        for arg in args:
            if arg.startswith("--coverage="):
                arg = f"--coverage={work / 'coverage.json'}"
            elif arg.startswith("--result="):
                arg = f"--result={work / 'result.json'}"
            new_args.append(arg)
        if wave_scope is not None:
            new_args[:0] = [f"--wave={work / 'wave.vcd'}", f"--wave-scope={wave_scope}"]
        display = ["kirimasim", *("--wave=<baseline>/wave.vcd" if a.startswith("--wave=")
                                  else "--coverage=<baseline>/coverage.json" if a.startswith("--coverage=")
                                  else "--result=<baseline>/result.json" if a.startswith("--result=")
                                  else a for a in new_args)]
        execution = procs.run([str(simulator), *new_args], cwd or work, BASELINE_TIMEOUT_S,
                              work / "stdout.txt", work / "stderr.txt", display)
        record: dict[str, Any] = {"execution": execution.record(), "seed": seed}
        if execution.timed_out:
            raise _fail(f"{BASELINE_TIMEOUT_S} 秒で終わりませんでした")
        try:
            result = load_json_strict((work / "result.json").read_bytes())
            new = load_json_strict((work / "coverage.json").read_bytes())
        except (OSError, JsonError) as error:
            raise _fail(f"結果ファイルかカバレッジを読めません（{error}）。stderr を確かめてください") from None
        reports = result.get("reports") if isinstance(result, dict) else None
        if (not isinstance(reports, dict) or result.get("exit_code") != 0
                or (result.get("end") or {}).get("reason") != "finish"
                or any(reports.get(k) != 0 for k in ("error", "fatal", "assertion_failures"))):
            raise _fail("元の実行と違い、正常に完走しませんでした（エラーかアサーション失敗があります）")
        if result.get("seed") != seed:
            raise _fail(f"seed が {result.get('seed')!r} で、元の実行の {seed} と違います")
        if not isinstance(new, dict):
            raise _fail("カバレッジがオブジェクトではありません")
        differences = [key for key in COMPARED if new.get(key) != coverage.get(key)]
        # A newer simulator may supply names for an old run. A name table used
        # to select a point, however, must be reproduced before publishing it.
        if "sources" in coverage and new.get("sources") != coverage["sources"]:
            differences.append("sources")
        record["differences"] = differences
        if "design" in differences:
            raise _fail("design が元の実行と違います。シミュレーションの後で DUT かテストベンチが変わっています。"
                        "古いカバレッジを根拠にしないでください")
        if differences:
            raise _fail(f"カバレッジの {', '.join(differences)} が元の実行と違います。同じ引数と種でも"
                        "結果が再現しません。古いカバレッジを根拠にしないでください")
        return Baseline(work, record)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def move_into(baseline: Baseline, target: Path) -> None:
    try:
        shutil.move(str(baseline.directory), str(target))
    except OSError as error:
        raise UnrError(f"基準再実行の記録を出力先に移せません（{error}）") from None
