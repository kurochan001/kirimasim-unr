"""The formal manifest for kirimasim-regress (U1d, spec OUT-01 ``formal.json``).

kirimasim-regress (M8) reads a runner's ``formal.json`` with the schema
``kirimasim-regress.formal/1`` and judges its checks by the rules of the
regression plan. ``analyze --regress-out DIR`` writes one ``cover`` check
per target, named by the target's ID, with the trace paths relative to
``DIR``, the attempt's ``out/`` that the runner gives.

The form has no state for a cover proven unreachable (request G1), and the
manifest must not become a way round the review. A point the proof decided
is given by what the searches said, and nothing of the proof, the
candidates or the exclusions goes in (acceptance test R02).

The form was read from kirimasim-regress pull request 2 (d9702782):
``src/kirimasim_regress/run/formal.py`` and ``plan/formal_rules.py``.
The pull request was merged into main as 0ff3547 with the same tree.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .errors import InputError

SCHEMA = "kirimasim-regress.formal/1"
MANIFEST = "formal.json"
# A check's name is one or more of these joined by "/" (kirimasim-regress plan/values.py NAME).
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
# The checkers' executables by the names of their projects, so a renamed file names the same tool.
PRODUCTS = {"informal": ("kirimasim-formal", "informal"), "native": ("kirimasim-formal-native",)}
ERROR_VERDICTS = ("ERROR", "MAPPING_ERROR", "INCONSISTENT", "DISAGREEMENT")
OPTION = "--regress-out"


def root(text: str, out_text: str) -> Path:
    """The attempt's ``out/``: an existing directory that will hold the new output directory."""
    display = f"{OPTION} {text}"
    path = Path(text)
    if not path.is_dir():
        raise InputError(display, None, "ディレクトリがありません。回帰の試行の out/ を指定してください")
    base = path.resolve()
    out = Path(out_text).resolve()
    if out == base or not out.is_relative_to(base):
        raise InputError(display, None, f"出力先 {out_text} がこのディレクトリの下にありません。"
                                        "回帰はトレースを out/ の下からしか読みません")
    return base


def check_names(ids: list[str]) -> None:
    """Every target ID must be a name that kirimasim-regress accepts for a check."""
    bad = [i for i in ids if not NAME.fullmatch(i)]
    if bad:
        raise InputError(OPTION, None, f"対象の ID {', '.join(bad)} は回帰のチェックの名前にできません"
                                       "（英数字と _ . - で100文字まで、先頭は英数字か _）")


def _answer(outcome: dict[str, Any]) -> tuple[str, str]:
    """The searches' answer: the point's verdict, or U1's when the proof decided the point."""
    search = outcome.get("search")
    if search is not None:
        return search["verdict"], search["reason"]
    return outcome["verdict"], outcome["reason"]


def _check(target_id: str, outcome: dict[str, Any], out: Path, base: Path, depth: int,
           seconds: dict[str, float]) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": target_id, "kind": "cover", "mode": "cover"}
    if outcome["verdict"] in ERROR_VERDICTS:
        return dict(entry, status="error")
    verdict, reason = _answer(outcome)
    records: dict[str, dict[str, Any]] = outcome.get("backends", {})
    if verdict == "REACHABLE":
        # The first checker whose witness replayed, in the plan's order: its replay's waveform of the DUT.
        found = next(((n, r) for n, r in records.items() if r.get("witness") == "REPLAYED"), None)
        if found is None:
            return dict(entry, status="error")
        name, record = found
        trace = out / record["check"] / "replay" / f"replay-{record['sample'] + 1}" / "wave.vcd"
        if not trace.is_file():
            return dict(entry, status="error")
        return dict(entry, status="reached", depth=depth, engine=name, **_seconds(seconds, name),
                    trace=trace.resolve().relative_to(base).as_posix())
    if reason == "NOT_REACHED_WITHIN_DEPTH":
        # A manual bin condition may miss samples of the real covergroup.
        # Even a complete search of that hint cannot satisfy a regression's
        # "unreached" rule on the measured bin. Replay attests only to hits.
        if "bin_target" in outcome:
            return dict(entry, status="unknown")
        name = next((n for n, r in records.items() if r.get("status") == "NOT_REACHED"), None)
        if name is None:
            return dict(entry, status="unknown")
        return dict(entry, status="unreached", depth=depth, engine=name, **_seconds(seconds, name))
    if reason == "TIMEOUT":
        return dict(entry, status="timeout")
    if verdict in ERROR_VERDICTS:
        return dict(entry, status="error")
    return dict(entry, status="unknown")


def _seconds(seconds: dict[str, float], name: str) -> dict[str, float]:
    return {"seconds": round(seconds[name], 3)} if name in seconds else {}


def manifest(ids: list[str], outcomes: dict[str, dict[str, Any]], out: Path, base: Path, depth: int,
             tools: list[dict[str, str]], seconds: dict[str, float]) -> dict[str, Any]:
    """The ``formal.json`` document: the tools, then one check per target in the plan's order."""
    checks = [_check(i, outcomes[i], out.resolve(), base, depth, seconds) for i in ids]
    return {"schema": SCHEMA, "tools": tools, "checks": checks}


def tool_list(version: str, simulator: dict[str, Any], hashes: dict[str, Any]) -> list[dict[str, str]]:
    """Each tool by name and version: UNR, the simulator of the test, the checkers and the replaying kirimasim.

    The checkers report no version, so an executable is given by its SHA-256.
    """
    tools = [{"name": "kirimasim-unr", "version": version}]
    tools.append({"name": str(simulator.get("name", "kirimasim")),
                  "version": " ".join(str(simulator[k]) for k in ("version", "commit") if simulator.get(k))})
    for backend, products in PRODUCTS.items():
        if backend in hashes:
            for product, digest in zip(products, hashes[backend].values()):
                tools.append({"name": product, "version": f"sha256:{digest}"})
    if "replay_simulator" in hashes:
        tools.append({"name": "kirimasim (replay)", "version": f"sha256:{hashes['replay_simulator']}"})
    return tools
