"""Stand-ins for Certifaiger, aigsim, aigsplit, aigtocnf and Kissat in the U2b tests.

The first argument names the tool (the wrappers in the tools directory pass
it). The fake shell writes ``label=<cover>`` into every certificate and
trace, and the fakes pass that label along, so that a scenario can break the
check of one cover. Without changes every check passes.

The environment variable FAKE_CHECKERS names a JSON file of changes (see
``SCENARIO``). Every call is logged in FAKE_CHECKERS_LOG when that is set.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

SCENARIO = {
    "refuse": [],     # Certifaiger exits 1 for these labels.
    "sat": [],        # Kissat finds a condition satisfiable (exit 10).
    "slow": [],       # Kissat sleeps past any time limit.
    "bad_trace": [],  # aigsim does not reach the bad output.
}


def scenario() -> dict:
    data = dict(SCENARIO)
    path = os.environ.get("FAKE_CHECKERS")
    if path:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return data


def label_of(path: str) -> str:
    match = re.search(r"label=(\S+)", Path(path).read_text(encoding="utf-8"))
    return match.group(1) if match else ""


def main() -> int:
    tool, argv = sys.argv[1], sys.argv[2:]
    log = os.environ.get("FAKE_CHECKERS_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps([tool] + argv) + "\n")
    s = scenario()
    if tool == "certifaiger":
        model, cert, out = argv
        label = label_of(cert)
        if label in s["refuse"]:
            print("certifaiger: witness does not fit the model")
            return 1
        Path(out).write_text(f"label={label}\n", encoding="utf-8")
        return 0
    if tool == "aigsplit":
        _, check, _ = argv
        label = label_of(check)
        for part in ("Reset", "Transition", "Closure", "Safety"):
            Path(f"{part}.aig").write_text(f"label={label}\n", encoding="utf-8")
        return 0
    if tool == "aigtocnf":
        part, cnf = argv
        Path(cnf).write_text(Path(part).read_text(encoding="utf-8"), encoding="utf-8")
        return 0
    if tool == "kissat":
        label = label_of(argv[-1])
        if label in s["slow"]:
            time.sleep(30)
        return 10 if label in s["sat"] else 20
    if tool == "aigsim":
        label = label_of(argv[-1])
        if label in s["bad_trace"]:
            print("Trace is not a witness")
            return 0
        print("Trace is a witness for: { b0 }")
        return 0
    print(f"fake checker: unknown tool {tool}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
