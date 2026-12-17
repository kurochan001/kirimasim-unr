"""Repeat the paired FSM experiment, one temporary tree per encoding."""

import argparse
import json
import os
import random

from test_formal_machines import CommonMachines, READY


def exercise(table, top, flip):
    case = CommonMachines()
    try:
        case.setUp()
        mode = "certificate" if top == "split_fsm" else ""
        rows = case.exercise(table, flip, top, "checked", mode, details=True)
        samples = {row["id"]: row["backends"]["native"].get("sample") for row in rows}
        result = {"table": table, "samples": samples}
        if flip is not None:
            # CommonMachines already checks both engines against the graph.
            findings = case.documents("checked")["report"]["analysis"]["findings"]
            result.update(flip=flip, ap_next=findings[0]["sample"] if findings else None)
        return result
    except Exception as exc:
        raise RuntimeError(f"table={table:#06x}, top={top}, flip={flip}") from exc
    finally:
        case.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--pairs", type=int, help="first N of the 4096 pairs (default 2)")
    source.add_argument("--table", type=lambda s: int(s, 0), help="one unsigned 16-bit table, e.g. 0x0fa5")
    faults = parser.add_mutually_exclusive_group()
    faults.add_argument("--flip", type=int, choices=range(16), help="change one destination bit in the DUT")
    faults.add_argument("--all-flips", action="store_true", help="check the control and all 16 one-bit changes")
    args = parser.parse_args()
    if args.table is not None:
        if not 0 <= args.table < 65536:
            parser.error("table must be in 0..65535")
        tables = [args.table]
    else:
        count = 2 if args.pairs is None else args.pairs
        if not 1 <= count <= 4096:
            parser.error("pairs must be in 1..4096")
        tables = random.Random(20261217).sample(range(65536), 4096)[:count]
    if not READY or not os.access(os.environ.get("NATIVE_INDUCTION", ""), os.X_OK):
        parser.error("set FORMAL_TESTS, KIRIMASIM, FORK, PROOF_TOOLS, NATIVE_VECTORS and NATIVE_INDUCTION")
    flips = (None, *range(16)) if args.all_flips else (args.flip,)
    for table in tables:
        for flip in flips:
            split = exercise(table, "split_fsm", flip)
            packed = exercise(table, "packed_fsm", flip)
            if split != packed:
                raise ValueError(f"table={table:#06x}, flip={flip}: {split} != {packed}")
            print(json.dumps(split), flush=True)


if __name__ == "__main__":
    main()
