"""Generate common formal-tests DUTs in a temp tree and check their UNR outcomes.

Set FORMAL_TESTS to a trusted checkout providing machines.py. Only the
generator is loaded. Calculate first hits separately from the transition
table and the initial reset, including single-bit mutations.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import runpy
import subprocess
import unittest

from common_rtl import SharedRTL

ROOT = os.environ.get("FORMAL_TESTS")
GENERATOR = Path(ROOT) / "machines.py" if ROOT else None
READY = (GENERATOR and GENERATOR.is_file() and os.path.isdir(os.environ.get("PROOF_TOOLS", ""))
         and all(os.access(os.environ.get(name, ""), os.X_OK) for name in ("FORK", "KIRIMASIM", "NATIVE_VECTORS")))


def shortest(table: int, flip: int | None) -> tuple[dict[int, int], int | None]:
    """Breadth-first distances after reset. Each row holds a pair of two-bit destinations."""
    actual = table if flip is None else table ^ (1 << flip)
    first = {0: 1}
    frontier = [0]
    while frontier:
        following = []
        for state in frontier:
            for select in (0, 1):
                dest = (actual >> (4 * state + 2 * select)) & 3
                if dest not in first:
                    first[dest] = first[state] + 1
                    following.append(dest)
        frontier = following
    violation = first.get(flip // 4) if flip is not None else None
    return first, violation + 1 if violation is not None else None


def invariant(first: dict[int, int]) -> str:
    """Before the initial reset the register pair is free."""
    terms = ["at_start"]
    for state in sorted(first):
        hi, lo = ("hi" if state & 2 else "!hi"), ("lo" if state & 1 else "!lo")
        terms.append(f"({hi} && {lo})")
    return " || ".join(terms)


class Oracle(unittest.TestCase):
    def test_transitions_and_mutations(self):
        self.assertEqual(shortest(0x0FA5, None), ({0: 1, 1: 2, 2: 3, 3: 4}, None))
        self.assertEqual(shortest(0x0FA5, 8), ({0: 1, 1: 2, 2: 3, 3: 4}, 4))
        self.assertEqual(shortest(0, 0), ({0: 1, 1: 2}, 2))
        self.assertEqual(shortest(0, 15), ({0: 1}, None))
        self.assertEqual(shortest(0xA50F, 4), ({0: 1, 3: 2, 2: 3, 1: 4}, 5))


@unittest.skipUnless(READY, "未実施: FORMAL_TESTS、FORK、KIRIMASIM、NATIVE_VECTORS、PROOF_TOOLS を指定")
class CommonMachines(SharedRTL):
    def exercise(self, table: int, flip: int | None, top: str, name: str, induct: str = "", *,
                 details: bool = False, late: bool = False) -> list[dict]:
        """One machine through analyze. ``late`` adds a register that is still X one clock after the reset."""
        api = runpy.run_path(str(GENERATOR))
        machine = api["Machine"](table, flip)
        goals = api["GOALS"]
        self.extra_env = {"NATIVE": os.environ["NATIVE_INDUCTION" if induct else "NATIVE_VECTORS"]}
        # The last new state can occur at sample 4. A bad edge out of it
        # cannot violate ap_next until sample 5 (the sixth observation).
        depth = 6 if flip is not None else 5
        source = api["source"](top, machine)
        if late:
            self.assertEqual(source.count("  as_initial_reset: "), 1)
            source = source.replace("  as_initial_reset: ", "  logic late;\n  always_ff @(posedge clk) late <= hi;\n"
                                                            "  as_initial_reset: ")
        plan = self.measure(top, source, {"rst_n": 1, "sel": 1}, goals, depth, release=True)
        plan["formal"]["required"] = ["cp_q0"]
        if details:
            plan["formal"]["native_budget"] = {}
        plan["proof"] = {"routes": ["certificate"], "timeout_s": 30}
        first, violation = shortest(table, flip)
        if induct:
            plan["proof"]["routes"].append("induction")
            if induct == "certificate":
                plan["proof"]["import_invariants"] = True
            else:
                plan["proof"]["invariants"] = {goal: invariant(first) for q, goal in enumerate(goals) if q not in first}
        (self.tree.root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run = self.run_unr("analyze", "plan.json", "--out", f"out/{name}", "--rerun-baseline")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        docs = self.documents(name)
        rows = docs["report"]["results"]
        self.assertEqual([r["id"] for r in rows], list(goals))
        self.assertEqual((rows[0]["scan"], rows[0]["reason"]), ("HIT", "ALREADY_HIT"))
        for q, row in enumerate(rows[1:], 1):
            if details:
                checked = first[q] + 1 if q in first else plan["formal"]["depth"]
                self.assertEqual(row["backends"]["native"]["checked_samples"], checked)
            if q in first:
                self.assertEqual(row["verdict"], "REACHABLE")
                for tool in ("informal", "native"):
                    detail = row["backends"][tool]
                    self.assertEqual((detail["sample"], detail["witness"]), (first[q], "REPLAYED"))
            else:
                self.assertEqual((row["verdict"], row["proof"]["check"]), ("UNREACHABLE", "VALID"))
                if induct:
                    self.assertEqual(row["induction"]["status"], "ALL_UNSAT")
                    self.assertEqual(row["induction"]["origin"], induct)
                # The assertions use $past, for which InFormal makes registers that the DUT and its waveform do
                # not have. The proof does not depend on them; a register of the DUT still holds the point back.
                self.assertTrue(row["proof"]["unrelated_states"])
                self.assertEqual(row["proof"]["states_after_reset"]["x"], [f"{top}.late"] if late else [])
                self.assertEqual([r["code"] for r in row.get("withheld", [])], ["UNINITIALIZED_STATE"] if late else [])
        # The candidates are the states that the breadth-first search does not reach.
        self.assertEqual([c["id"] for c in docs["review"]["candidates"]],
                         [] if late else [goal for q, goal in enumerate(goals) if q not in first])
        found = sorted((f["backend"], f["id"], f["sample"]) for f in docs["report"]["analysis"]["findings"])
        expected = [] if violation is None else [(b, "ap_next", violation) for b in ("informal", "native")]
        self.assertEqual(found, expected)
        return rows[1:]

    def test_machines(self):
        for top in ("split_fsm", "packed_fsm"):
            for table, flip in ((0, None), (0x0FA5, None), (0, 0), (0, 15), (0x0FA5, 8), (0xA50F, 4)):
                with self.subTest(top=top, table=table, flip=flip):
                    self.exercise(table, flip, top, f"{top}-{table}-{flip}")

    @unittest.skipUnless(os.access(os.environ.get("NATIVE_INDUCTION", ""), os.X_OK),
                         "未実施: NATIVE_INDUCTION に --induct 対応版を指定")
    def test_induction_preserves_the_four_state_gate(self):
        for origin in ("plan", "certificate"):
            for flip, late in ((0, False), (15, False), (15, True)):
                with self.subTest(origin=origin, flip=flip, late=late):
                    self.exercise(0, flip, "split_fsm", f"{origin}-{flip}-{late}", induct=origin, late=late)

    @unittest.skipUnless(os.access(os.environ.get("NATIVE_K_INDUCTION", ""), os.X_OK),
                         "未実施: NATIVE_K_INDUCTION に1周期の履歴を扱える --k-induct 対応版を指定")
    def test_only_initialized_k_failures_replay(self):
        # The faulty row is three edges away from the initial reset.
        # A one-step counterexample assumes an arbitrary predecessor.
        for top in ("split_fsm", "packed_fsm"):
            with self.subTest(top=top):
                self.exercise(0x0FA5, 8, top, top)
                self.check_history(top)

    def check_history(self, top):
        from kirimasim_unr import __version__, backends, replay
        from kirimasim_unr.plan import FormalInput

        root = self.tree.root
        source = root / "dut.sv"
        findings = self.documents(top)["report"]["analysis"]["findings"]
        self.assertEqual({f["backend"]: f["sample"] for f in findings}, {"informal": 4, "native": 4})
        for k, status, code in ((1, "STEP_SAT", 4), (4, "BASE_FAILED", 1)):
            dest = root / f"{top}-k{k}"
            run = subprocess.run([os.environ["NATIVE_K_INDUCTION"], "--k-induct", "ap_next", top, str(k),
                                  source, dest], capture_output=True, timeout=60)
            self.assertEqual(run.returncode, code, run.stderr)
            data = json.loads((dest / "k-induction.json").read_bytes())
            self.assertEqual((data["status"], data["first_sample"], data["step_history_samples"]), (status, 1, 1))
            base = data["checks"]["base"]
            if status == "STEP_SAT":
                self.assertEqual(data["checks"]["step"]["status"], "SAT")
                self.assertEqual(base["status"], "UNSAT")
                self.assertNotIn("frames", base)
                continue
            self.assertEqual((base["status"], base["sample"]), ("SAT", 4))
            signals = data["signals"]
            self.assertIsNone(backends.check_signals(signals))
            self.assertIsNone(backends._check_trace(base["frames"], 4, signals))
            inputs = (FormalInput("rst_n", 1), FormalInput("sel", 1))
            witness = replay.witness_from_trace(base["frames"], 4, inputs, signals)
            ctx = replay.ReplayContext(Path(os.environ["KIRIMASIM"]), source.read_bytes(),
                                       source.read_text(encoding="utf-8"), top, "clk",
                                       frozenset({"ap_reset", "ap_next"}), frozenset({"as_initial_reset"}), __version__)
            before = replay._replay(ctx, witness, 4, dest / "before")
            full = replay._replay(ctx, witness, 5, dest / "after")
            self.assertEqual(before.assert_failures, [])
            self.assertEqual([f["label"] for f in full.assert_failures], ["ap_next"])
            states = replay.match_states(full.wave, replay.testbench_name(top), "clk", witness)
            self.assertIsNone(states.problem)
            self.assertEqual(set(states.initial_unknown), {"q"} if top == "packed_fsm" else {"hi", "lo"})
