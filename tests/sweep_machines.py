"""Repeat the paired FSM experiment, one temporary tree per encoding."""

import argparse
import json
import os
import random

from test_formal_machines import CommonMachines, READY


def exercise(table, top):
    case = CommonMachines()
    try:
        case.setUp()
        mode = "certificate" if top == "split_fsm" else ""
        rows = case.exercise(table, None, top, "checked", mode, details=True)
        return {row["id"]: row["backends"]["native"].get("sample") for row in rows}
    except Exception as exc:
        raise RuntimeError(f"table={table:#06x}, top={top}") from exc
    finally:
        case.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--pairs", type=int, help="first N of the 4096 pairs (default 2)")
    source.add_argument("--table", type=lambda s: int(s, 0), help="one unsigned 16-bit table, e.g. 0x0fa5")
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
    for table in tables:
        split = exercise(table, "split_fsm")
        packed = exercise(table, "packed_fsm")
        if split != packed:
            raise ValueError(f"table={table:#06x}: {split} != {packed}")
        print(json.dumps({"table": table, "samples": split}), flush=True)


if __name__ == "__main__":
    main()
