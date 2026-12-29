"""U3a: the base circuit without covers, its expected values, and the checks of a target table.

docs/example-u3 holds a copy of the L0 FSM without cover properties: two
``if`` statements watch the states 10 and 11 (acceptance tests, the U3 base
circuit). tests/fixtures/u3a holds its idle and drive runs with
``--code-coverage=line,branch``, and three wrong tables: the directions of
one ``if`` swapped, its ordinals shifted, and one arm narrowed.

The expected counts come from a hand-written model of the circuit, not
from the simulator. The table checks without a simulator use the fixture
coverage; with KIRIMASIM set, the monitors run in the real simulator.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from support import REPO, ScanCase

from kirimasim_unr import targets
from kirimasim_unr.errors import InputError
from kirimasim_unr.scan import prepare

EXAMPLE = REPO / "docs" / "example-u3"
FIXTURES = REPO / "tests" / "fixtures" / "u3a"
C01 = FIXTURES / "c01"
PLAN = "docs/example-u3/plan.json"
KIRIMASIM = os.environ.get("KIRIMASIM", "")
POINTS = ("seen10_branch", "seen10_line", "seen11_branch", "seen11_line")


def model(inputs: list[int]) -> dict[str, int]:
    """How often each statement and arm of fsm_seen.sv runs, edge by edge, from the declared state 00."""
    hi = lo = 0
    counts = {name: 0 for name in ("if_en", "if_en_true", "if_en_false", "hi_update", "lo_update", "if_10",
                                   "if_10_true", "if_10_false", "seen10_set", "if_11", "if_11_true",
                                   "if_11_false", "seen11_set")}

    def run(name: str, condition: bool = True) -> None:
        counts[name] += 1 if condition else 0

    for en in inputs:
        run("if_en"), run("if_en_true", en == 1), run("if_en_false", en == 0)
        run("hi_update", en == 1), run("lo_update", en == 1)
        run("if_10"), run("if_10_true", hi and not lo), run("if_10_false", not (hi and not lo))
        run("seen10_set", hi and not lo)
        run("if_11"), run("if_11_true", hi and lo), run("if_11_false", not (hi and lo)), run("seen11_set", hi and lo)
        if en:
            hi, lo = int(not hi and lo), int(not hi and not lo)
    return counts


def reachable() -> set[tuple[int, int]]:
    """Every state from 00 under any input sequence."""
    seen, frontier = {(0, 0)}, [(0, 0)]
    while frontier:
        hi, lo = frontier.pop()
        for nxt in ((hi, lo), (int(not hi and lo), int(not hi and not lo))):
            if nxt not in seen:
                seen.add(nxt)
                frontier.append(nxt)
    return seen


class U3aCase(ScanCase):
    def setUp(self) -> None:
        super().setUp()
        (self.tree.root / "docs" / "example-u3").mkdir(parents=True)
        for name in ("fsm_seen.sv", "tb.sv", "plan.json", "targets.json"):
            shutil.copyfile(EXAMPLE / name, self.tree.root / "docs" / "example-u3" / name)
        runs = self.tree.root / "runs" / "example-u3"
        runs.mkdir(parents=True)
        for name in ("idle.json", "idle-result.json", "drive.json", "drive-result.json"):
            shutil.copyfile(FIXTURES / name, runs / name)

    def use(self, mode: str) -> None:
        self.tree.edit(PLAN, lambda doc: doc["simulation"].update(
            result=f"../../runs/example-u3/{mode}-result.json", coverage=f"../../runs/example-u3/{mode}.json"))

    def prepared(self, mode: str) -> Any:
        self.use(mode)
        return prepare(str(self.tree.path(PLAN)))

    def table(self, name: str = "") -> targets.Table:
        path = FIXTURES / f"targets-{name}.json" if name else EXAMPLE / "targets.json"
        return targets.load(path, path.name)

    def code(self, mode: str) -> dict[tuple[str, int, int, int], int]:
        document = json.loads((FIXTURES / f"{mode}.json").read_text(encoding="utf-8"))
        return {(p["kind"], p["source"][1], p["source"][2], p["ordinal"]): p["count"]
                for p in document["code"]["points"] if p["instance"] == "tb.dut"}


class ExpectedValues(U3aCase):
    def test_reachable_states(self) -> None:
        # The acceptance tests' base circuit: 11 is never reached, so its two points are unreachable.
        self.assertEqual(reachable(), {(0, 0), (0, 1), (1, 0)})

    def test_counts_against_the_model(self) -> None:
        # Every target of the example table counts in the measurement as the model says (4 edges).
        table = self.table()
        for mode, en in (("idle", 0), ("drive", 1)):
            expected = model([en] * 4)
            measured = self.code(mode)
            for target in table.targets:
                with self.subTest(mode=mode, target=target.id):
                    self.assertEqual(measured[(target.kind, target.line, target.column, target.ordinal)],
                                     expected[target.id])

    def test_scan(self) -> None:
        for mode, classes in (("idle", ["MISS"] * 4), ("drive", ["HIT", "HIT", "MISS", "MISS"])):
            self.use(mode)
            run = self.scan(out=mode, plan=PLAN)
            self.assertEqual(run.code, 0, run.stderr)
            points = self.documents(mode)["points"]["points"]
            self.assertEqual([p["id"] for p in points], list(POINTS))
            self.assertEqual([p["scan"] for p in points], classes, mode)


def _unknown_parent_last(document: dict) -> None:
    rows = document["targets"]
    row = next(r for r in rows if r["id"] == "if_10")
    rows.remove(row)
    rows.append(dict(row, parent="nope"))


class TableForm(U3aCase):
    def load_changed(self, change: Any) -> None:
        document = json.loads((EXAMPLE / "targets.json").read_text(encoding="utf-8"))
        change(document)
        path = self.tree.root / "changed.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        targets.load(path, "changed.json")

    def test_refused(self) -> None:
        cases = {
            "schema": (lambda d: d.update(schema="x"), "schema"),
            "extra member": (lambda d: d.update(notes=""), "欄は"),
            "generator": (lambda d: d.update(generator={"name": "g"}), "generator"),
            "definitions": (lambda d: d.update(definitions="code-3"), "definitions"),
            "hash": (lambda d: d.update(source_sha256="abc"), "source_sha256"),
            "empty": (lambda d: d.update(targets=[]), "targets"),
            "id": (lambda d: d["targets"][0].update(id="1x"), "targets[0].id"),
            "same id": (lambda d: d["targets"][1].update(id="if_en"), "二度"),
            "kind": (lambda d: d["targets"][0].update(kind="fsm"), "targets[0].kind"),
            "signal on a line": (lambda d: d["targets"][0].update(signal="hi"), "targets[0].signal"),
            "line with an arm": (lambda d: d["targets"][0].update(arm="true"), "targets[0].arm"),
            "branch without an arm": (lambda d: d["targets"][1].update(arm=""), "targets[1].arm"),
            "lower instance": (lambda d: d["targets"][0].update(instance="u"), "DUT 直下"),
            "semicolon": (lambda d: d["targets"][0].update(condition="en; x"), ";"),
            "comment": (lambda d: d["targets"][0].update(condition="en // x"), ";"),
            "parentheses": (lambda d: d["targets"][0].update(condition="(en"), "括弧"),
            "same point": (lambda d: d["targets"].append(dict(d["targets"][0], id="again")), "同じ点"),
            "line zero": (lambda d: d["targets"][0].update(line=0), "targets[0].line"),
            "parent of an arm": (lambda d: d["targets"][1].update(parent="if_10_true"), "line の目標だけ"),
            "unknown parent": (lambda d: d["targets"][3].update(parent="nothing"), "branch の目標ではありません"),
            "line as parent": (lambda d: d["targets"][3].update(parent="if_en"), "branch の目標ではありません"),
            "cycle": (lambda d: (d["targets"][0].update(parent="if_10_true"), d["targets"][5].update(parent="if_en_true")),
                      "循環"),
            # A later row's unknown parent, met while an earlier row walks up (review of U3c, finding 5).
            "unknown parent above": (_unknown_parent_last, "branch の目標ではありません"),
            # An arm is the simulator's: true, false, a case item's decimal index, or default (C01).
            "case item with a zero": (lambda d: d["targets"][1].update(arm="01"), "case の項目の番号"),
            "case item by value": (lambda d: d["targets"][1].update(arm="2'd1"), "case の項目の番号"),
        }
        for name, (change, needle) in cases.items():
            with self.subTest(name):
                with self.assertRaises(InputError) as caught:
                    self.load_changed(change)
                self.assertIn(needle, caught.exception.message)

    def test_default_parameters(self) -> None:
        self.load_changed(lambda d: d.update(default_parameters={"W": "001", "MASK": "0" * 64}))
        for bad in ({}, [], None, {"x": 1}, {"x": ""}, {"x": "01z"}, {"x": "1" * 65}, {"u.x": "1"}):
            with self.subTest(bad=bad), self.assertRaises(InputError):
                self.load_changed(lambda d: d.update(default_parameters=bad))

    def test_for_another_design(self) -> None:
        prep = self.prepared("idle")
        table = self.table()
        dut = prep.dut.data.decode("utf-8")
        cases = {
            "top": ("fsm", "clk", prep.dut.sha256, dut, "top"),
            "clock": ("fsm_seen", "clock", prep.dut.sha256, dut, "clock"),
            "source": ("fsm_seen", "clk", "0" * 64, dut, "source_sha256"),
            "labels": ("fsm_seen", "clk", prep.dut.sha256, dut + "// unr_t_x\n", "衝突"),
        }
        for name, (top, clock, sha, text, needle) in cases.items():
            with self.subTest(name):
                with self.assertRaises(InputError) as caught:
                    targets.check_table(table, top, clock, sha, text)
                self.assertIn(needle, caught.exception.message)
        targets.check_table(table, "fsm_seen", "clk", prep.dut.sha256, dut)


class Structure(U3aCase):
    def test_chains(self) -> None:
        table = self.table()
        by_id = table.by_id()
        chain = lambda i: [s.id for s in table.chain(by_id[i])]
        self.assertEqual(chain("seen11_set"), ["seen11_set", "if_11"])
        self.assertEqual(chain("if_11_true"), ["if_11"])
        self.assertEqual(chain("hi_update"), ["hi_update", "if_en"])
        self.assertEqual(chain("if_en"), ["if_en"])
        self.assertEqual(table.affected(by_id["seen11_set"]), {"if_11", "if_11_true", "if_11_false", "seen11_set"})
        self.assertEqual(table.affected(by_id["if_en"]), {"if_en", "if_en_true", "if_en_false", "hi_update", "lo_update"})
        self.assertEqual([s.id for s, _, _ in table.checks()],
                         ["if_en", "hi_update", "lo_update", "if_10", "seen10_set", "if_11", "seen11_set"])

    def test_four_state_constructs(self) -> None:
        # What a generated two-valued condition could hide (review of U3c, finding 4). Comments aside.
        text = ("case (en) 1'b0: y <= 0; 1'bx: y <= 1; endcase // 1'bz\n"
                "if (a === b) q <= 4'hz; casez (s) endcase if ($isunknown(d)) r <= 'x;")
        self.assertEqual(targets.four_state_constructs(text), ["'bx", "===", "'hz", "casez", "$isunknown"])
        self.assertEqual(targets.four_state_constructs((EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")), [])
        # White space may stand between the base and the digits.
        self.assertEqual(targets.four_state_constructs("a <= 2'b 1x; b <= 4'h\tz; c <= 'b ?;"),
                         ["'b 1x", "'h\tz", "'b ?"])
        self.assertEqual(targets.four_state_constructs("a <= 1'b 1; b <= 4'hf ? '0 : '1; x <= 2'd 3;"), [])

    def test_monitor_conditions(self) -> None:
        dut = (EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")
        monitored, _ = targets.monitor_source(dut, self.table(), "clk")
        # The assignment against its parent arm; the statement against its two arms.
        self.assertIn("unr_x_seen11_set: cover property (@(posedge clk) "
                      "((((hi && lo) != 1'b0) != ((hi && lo) != 1'b0))));", monitored)
        self.assertIn("unr_x_if_11: cover property (@(posedge clk) ((((1'b1) != 1'b0) != "
                      "(((hi && lo) || (!(hi && lo))) != 1'b0)) || ((hi && lo) && (!(hi && lo)))));", monitored)


class Mapping(U3aCase):
    def check(self, table: targets.Table, mode: str = "idle") -> dict[str, str]:
        prep = self.prepared(mode)
        result = targets.check_mapping(table, prep.coverage.code, "tb.dut")
        return {k: v[0] for k, v in result.problems.items()}

    def test_example(self) -> None:
        self.assertEqual(self.check(self.table()), {})

    def test_other_file_cannot_supply_a_target_count(self) -> None:
        rows = self.prepared("idle").coverage.code
        table = self.table()
        point = next(p for p in rows if p.instance == "tb.dut" and p.kind == "line" and p.source[1:] == (8, 5))
        foreign = replace(point, source=(21, *point.source[1:]), source_name="other.sv")
        for order in (rows + (foreign,), (foreign,) + rows):
            result = targets.check_mapping(table, order, "tb.dut", "fsm_seen.sv")
            self.assertIn("DUPLICATE_NAME", {reason for reason, _ in result.problems.values()})
        renamed = tuple(foreign if p == point else p for p in rows)
        result = targets.check_mapping(table, renamed, "tb.dut", "fsm_seen.sv")
        self.assertIn("SOURCE_MISMATCH", {reason for reason, _ in result.problems.values()})

    def test_shifted_ordinals(self) -> None:
        # C08: the arm tells a shifted ordinal; the whole statement goes.
        self.assertEqual(self.check(self.table("shifted")),
                         {"if_10_true": targets.ARM_MISMATCH, "if_10_false": targets.ARM_MISMATCH})

    def test_swapped_directions_pass_the_mapping(self) -> None:
        # Positions and arms are right; only the counts can tell (Counts below).
        self.assertEqual(self.check(self.table("swapped")), {})

    def test_incomplete_statements(self) -> None:
        table = self.table()
        without_false = targets.Table(**{**table.__dict__, "targets": tuple(
            t for t in table.targets if t.id != "if_10_false")})
        self.assertEqual(self.check(without_false), {"if_10_true": targets.DECISION_INCOMPLETE})
        without_line = targets.Table(**{**table.__dict__, "targets": tuple(
            t for t in table.targets if t.id != "if_11")})
        self.assertEqual(self.check(without_line), {"if_11_true": targets.DECISION_INCOMPLETE,
                                                    "if_11_false": targets.DECISION_INCOMPLETE})
        elsewhere = targets.Table(**{**table.__dict__, "targets": tuple(
            targets.Target(**{**t.__dict__, "line": 99}) if t.id == "seen10_set" else t for t in table.targets)})
        self.assertEqual(self.check(elsewhere), {"seen10_set": targets.TARGET_NOT_FOUND})


class Monitors(U3aCase):
    def test_lines_stay_in_place(self) -> None:
        dut = (EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")
        monitored, line = targets.monitor_source(dut, self.table(), "clk")
        self.assertEqual(line, 15)
        before, after = dut.split("\n"), monitored.split("\n")
        self.assertEqual(len(before), len(after))
        for number, (old, new) in enumerate(zip(before, after), 1):
            if number != line:
                self.assertEqual(old, new, number)
        self.assertTrue(after[line - 1].endswith("endmodule"))
        self.assertIn("unr_t_if_10_true: cover property (@(posedge clk) (hi && !lo));", after[line - 1])
        self.assertIn("unr_x_if_10: cover property", after[line - 1])

    def test_comments_and_strings_do_not_end_the_module(self) -> None:
        # The words "module" and "endmodule" in a comment or a string are not the module's.
        dut = (EXAMPLE / "fsm_seen.sv").read_text(encoding="utf-8")
        cases = {
            "before the module": "/* module fsm_seen(input logic clk);\nendmodule */\n" + dut,
            "inside": dut.replace("endmodule", "  // the next endmodule ends it\n"
                                               "  initial $display(\"endmodule\");\nendmodule"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                monitored, line = targets.monitor_source(text, self.table(), "clk")
                row = monitored.split("\n")[line - 1]
                self.assertEqual(text.split("\n")[line - 1], "endmodule")
                self.assertTrue(row.startswith("unr_t_") and row.endswith("endmodule"), row[:80])

    def counted(self, mode: str, table: targets.Table, change: Any = None) -> targets.Check:
        """check_counts on a made-up monitor run: the fixture's points and the model's monitor counts."""
        prep = self.prepared(mode)
        coverage = json.loads((FIXTURES / f"{mode}.json").read_text(encoding="utf-8"))
        expected = model([1 if mode == "drive" else 0] * 4)
        directives = [{"kind": "cover-property", "name": f"tb.dut.{t.label}", "successes": expected[t.id] if t.condition ==
                       next(u for u in self.table().targets if u.id == t.id).condition else 4 - expected[t.id]}
                      for t in table.targets]
        directives += [{"kind": "cover-property", "name": f"tb.dut.unr_x_{s.id}", "successes": 0}
                       for s, _, _ in table.checks()]
        coverage["directives"] = directives
        if change:
            change(coverage)
        result = targets.check_mapping(table, prep.coverage.code, "tb.dut")
        run = targets.MonitorRun(self.tree.root, {}, coverage)
        targets.check_counts(table, result, prep.coverage.code, "tb.dut", run, 15)
        return result

    def test_example_counts(self) -> None:
        for mode in ("idle", "drive"):
            result = self.counted(mode, self.table())
            self.assertEqual((result.problems, result.record["counts"]["status"]), ({}, "CONSISTENT"), mode)

    def test_ambiguous_or_invalid_counts(self) -> None:
        def twin(doc):
            points = doc["code"]["points"]
            points.insert(0, dict(points[0], source=[999, *points[0]["source"][1:]], count=999))

        for change in (twin, lambda d: d["directives"].insert(0, dict(d["directives"][0], successes=9)),
                       lambda d: d["directives"][0].update(kind="cover-sequence"),
                       lambda d: d["directives"][0].update(successes=False),
                       lambda d: d["code"]["points"][0].update(source=[1]),
                       lambda d: d["code"]["points"][0].update(count=False)):
            with self.subTest(change=change):
                result = self.counted("idle", self.table(), change)
                self.assertEqual(result.record["counts"]["status"], "NOT_RUN")
                self.assertEqual(len(result.problems), len(self.table().targets))

    def test_swapped_counts(self) -> None:
        # C08: the directions are told apart by their counts; the whole branch kind fails (spec section 7).
        result = self.counted("idle", self.table("swapped"))
        self.assertEqual(result.record["counts"]["status"], "MISMATCH")
        branches = {t.id for t in self.table().targets if t.kind == "branch"}
        self.assertEqual({k: v[0] for k, v in result.problems.items()},
                         {i: targets.TARGET_COUNT_MISMATCH for i in branches})

    def test_design_changed(self) -> None:
        def change(coverage: dict) -> None:
            for row in coverage["code"]["points"]:
                if row["instance"] == "tb.dut" and row["source"][1:] == [9, 7]:
                    row["count"] += 1
        result = self.counted("idle", self.table(), change)
        self.assertEqual(result.record["counts"]["status"], "CHANGED")
        self.assertEqual({v[0] for v in result.problems.values()}, {targets.MONITOR_CHANGED_DESIGN})
        self.assertEqual(len(result.problems), len(self.table().targets))

    def test_decision_monitor_succeeds(self) -> None:
        def change(coverage: dict) -> None:
            next(d for d in coverage["directives"] if d["name"] == "tb.dut.unr_x_if_11")["successes"] = 1
        result = self.counted("drive", self.table(), change)
        # The statement, its arms and the assignment anchored under its true arm.
        self.assertEqual({k: v[0] for k, v in result.problems.items()},
                         {i: targets.DECISION_VIOLATED for i in ("if_11", "if_11_true", "if_11_false", "seen11_set")})

    def test_no_monitor_run(self) -> None:
        prep = self.prepared("idle")
        table = self.table()
        result = targets.check_mapping(table, prep.coverage.code, "tb.dut")
        run = targets.MonitorRun(self.tree.root, {"problem": "読めません"}, None)
        targets.check_counts(table, result, prep.coverage.code, "tb.dut", run, 15)
        self.assertEqual(result.record["counts"]["status"], "NOT_RUN")
        self.assertEqual(len(result.problems), len(table.targets))


def c01_model(en: int, edges: int = 4) -> dict[str, int]:
    """How often each statement and arm of tests/fixtures/u3a/c01/c01.sv runs, from the declared st = 0."""
    st = 0
    counts: dict[str, int] = {}

    def run(name: str, condition: bool = True) -> None:
        counts[name] = counts.get(name, 0) + (1 if condition else 0)

    for _ in range(edges):
        run("if_en"), run("if_en_true", en == 1), run("if_en_false", en == 0)
        run("if_st3", en == 1), run("if_st3_true", en == 1 and st == 3), run("if_st3_false", en == 1 and st != 3)
        run("n_set", en == 1 and st == 3)
        run("a_set"), run("b_set"), run("case_st")
        for item in range(3):
            run(f"case_st_{item}", st == item), run(f"st_from_{item}", st == item)
        run("case_st_default", st == 3), run("d_set", st == 3)
        st = {0: 1, 1: 2, 2: 0}.get(st, st)
    return counts


class CaseC01(ScanCase):
    """C01: a nested if under a false outer condition, two statements on one line, a case with a default.

    tests/fixtures/u3a/c01 holds the circuit, its idle and drive runs with
    ``--code-coverage=line,branch`` (kirimasim b88a32a6, the timing set to 0),
    a hand-written table and a plan of the points idle misses.
    """

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(C01, self.tree.root / "c01")

    def table(self) -> targets.Table:
        return targets.load(C01 / "targets.json", "targets.json")

    def changed(self, change: Any) -> targets.Table:
        document = json.loads((C01 / "targets.json").read_text(encoding="utf-8"))
        change({t["id"]: t for t in document["targets"]})
        path = self.tree.root / "changed.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return targets.load(path, "changed.json")

    def prepared(self, mode: str) -> Any:
        other = "drive" if mode == "idle" else "idle"
        self.tree.edit("c01/plan.json", lambda doc: (
            doc["simulation"].update(result=f"{mode}-result.json", coverage=f"{mode}.json"),
            doc.update(code_target_runs=[{"result": f"{other}-result.json", "coverage": f"{other}.json"}])))
        return prepare(str(self.tree.path("c01/plan.json")))

    def test_counts_against_the_model(self) -> None:
        # The simulator: the inner if runs only under en; each line of the case is its own statement; the two
        # statements on line 8 are two points; the written default is never taken (st stays in 0, 1, 2).
        for mode, en in (("idle", 0), ("drive", 1)):
            document = json.loads((C01 / f"{mode}.json").read_text(encoding="utf-8"))
            measured = {(p["kind"], p["source"][1], p["source"][2], p["ordinal"]): (p["arm"], p["count"])
                        for p in document["code"]["points"] if p["instance"] == "tb.dut"}
            expected = c01_model(en)
            for target in self.table().targets:
                with self.subTest(mode=mode, target=target.id):
                    self.assertEqual(measured[(target.kind, target.line, target.column, target.ordinal)],
                                     (target.arm, expected[target.id]))

    def test_scan(self) -> None:
        run = self.scan(out="scan", plan="c01/plan.json")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        points = self.documents("scan")["points"]["points"]
        self.assertEqual({p["scan"] for p in points}, {"MISS"})
        self.assertEqual(len(points), 7)

    def test_mapping(self) -> None:
        prep = self.prepared("idle")
        problems = lambda table: {k: v[0] for k, v in
                                  targets.check_mapping(table, prep.coverage.code, "tb.dut").problems.items()}
        self.assertEqual(problems(self.table()), {})
        # The items' indices swapped with their ordinals kept: the arms tell (C08 for a case).
        swapped = self.changed(lambda t: (t["case_st_0"].update(arm="1"), t["case_st_1"].update(arm="0")))
        self.assertEqual(problems(swapped), {i: targets.ARM_MISMATCH
                                             for i in ("case_st_0", "case_st_1", "case_st_2", "case_st_default")})
        # Without the default the arms do not cover the statement's points.
        without = targets.Table(**{**self.table().__dict__, "targets": tuple(
            t for t in self.table().targets if t.id not in ("case_st_default", "d_set"))})
        self.assertEqual(set(problems(without).values()), {targets.DECISION_INCOMPLETE})

    def test_structure(self) -> None:
        table = self.table()
        by_id = table.by_id()
        chain = lambda i: [s.id for s in table.chain(by_id[i])]
        self.assertEqual(chain("d_set"), ["d_set", "case_st"])
        self.assertEqual(chain("case_st_default"), ["case_st"])
        self.assertEqual(chain("n_set"), ["n_set", "if_st3", "if_en"])
        self.assertEqual(chain("b_set"), ["b_set"])
        statement = by_id["case_st"]
        condition = targets.structure_condition(statement, table.arms(statement), None)
        # Four arms: one of them while the statement runs, and no two at once (six pairs).
        self.assertEqual(condition.count("&&"), 6)
        self.assertIn("!(st == 2'd0 || st == 2'd1 || st == 2'd2)", condition)

    def test_branch_statements(self) -> None:
        # Where kirimasim b88a32a6 puts branch points: at an if or case statement, its unique or priority
        # included; a ?: has its arms at its condition, which may count both on X (spec section 7).
        dut = ("module t(input logic clk, en);\n"
               "  always_ff @(posedge clk) begin\n"
               "    a <= en ? 1'b1 : b;\n"
               "    unique case (en) 1'b0: b <= 1'b0; default: ; endcase\n"
               "    priority if (en) b <= 1'b1; else if (b) b <= 1'b0; /* if */ c <= 1'b0;\n"
               "  end\n"
               "endmodule\n")
        arm = lambda line, column: targets.Target("x", "branch", "", line, column, 0, "true", "en")
        self.assertIsNone(targets.branch_problem(arm(4, 5), dut))
        self.assertIsNone(targets.branch_problem(arm(5, 5), dut))
        self.assertIsNone(targets.branch_problem(arm(5, 38), dut))
        commented = dut.split("\n")[4].index("/* if") + 4  # The column of the if in the comment.
        for line, column in ((3, 11), (5, 50), (5, commented), (9, 1)):
            self.assertIn("?:", targets.branch_problem(arm(line, column), dut), (line, column))
        for target in self.table().targets:
            if target.kind == "branch":
                self.assertIsNone(targets.branch_problem(target, (C01 / "c01.sv").read_text(encoding="utf-8")))

    def test_positions_in_bytes(self) -> None:
        # The measurement counts columns in UTF-8 bytes: 日本語 takes nine.
        dut = ("module t(input logic clk, en);\n"
               "  /* 日本語 */ logic q = 1'b0;\n"
               "  always_ff @(posedge clk) begin /* 日本語 */ if (en) q <= 1'b1; end\n"
               "endmodule\n")
        branch = targets.Target("b", "branch", "", 3, 50, 0, "true", "en")
        toggle = targets.Target("q_rise", "toggle", "", 2, 25, 0, "rise@0", "!q && en", "", "q")
        self.assertIsNone(targets.branch_problem(branch, dut))
        self.assertIsNone(targets.scope_problem(branch, dut, "t"))
        self.assertIsNone(targets.register_problem(toggle, dut, "t", "clk"))
        table = targets.Table("t", "0" * 64, {"name": "n", "version": "1"}, "code-2", "t", "clk", "1" * 64, (toggle,))
        targets.check_table(table, "t", "clk", "1" * 64, dut)
        in_characters = targets.Target(**{**toggle.__dict__, "column": 19})
        with self.assertRaises(InputError):
            targets.check_table(targets.Table(**{**table.__dict__, "targets": (in_characters,)}), "t", "clk",
                                "1" * 64, dut)

    def test_scope(self) -> None:
        # Review of U4a, finding 3, for statements: the monitors read the module's names, so a statement must be
        # in a procedural block of the module itself that declares no names of its own.
        dut = (C01 / "c01.sv").read_text(encoding="utf-8")
        for target in self.table().targets:
            self.assertIsNone(targets.scope_problem(target, dut, "c01"), target.id)
        line = lambda number, column: targets.Target("x", "line", "", number, column, 0, "", "1'b1")
        cases = {
            "if (1) begin : g\n  always_ff @(posedge clk) if (en) n <= 1'b1;\nend": (17, 28, "generate"),
            "function automatic logic f(logic en);\n  if (en) return 1'b1;\n  return 1'b0;\nendfunction": (
                17, 3, "function"),
            "always_ff @(posedge clk) begin : b\n  logic en;\n  if (en) n <= 1'b1;\nend": (18, 3, "宣言"),
        }
        for text, (number, column, needle) in cases.items():
            with self.subTest(text):
                changed = dut.replace("endmodule", text + "\nendmodule")
                self.assertEqual(changed.split("\n")[number - 1][column - 1:column + 1], "if")
                self.assertIn(needle, targets.scope_problem(line(number, column), changed, "c01"))


@unittest.skipUnless(KIRIMASIM and os.access(KIRIMASIM, os.X_OK),
                     "未実施: KIRIMASIM に P12 M1 以降の kirimasim を指定すると、実際に監視を加えて確かめます")
class RealCaseC01(CaseC01):
    def test_outputs_match_the_fixtures(self) -> None:
        work = self.tree.root / "c01"
        for mode in ("idle", "drive"):
            process = subprocess.run(
                [KIRIMASIM, "--state=4", "--top=tb", "--code-coverage=line,branch", f"--coverage={mode}.json",
                 f"--result={mode}-result.json", "c01.sv", "tb.sv", f"+{mode}"],
                cwd=work, capture_output=True, text=True, timeout=300)
            self.assertEqual(process.returncode, 0, process.stderr)
            fixture = json.loads((C01 / f"{mode}.json").read_text(encoding="utf-8"))
            coverage = json.loads((work / f"{mode}.json").read_text(encoding="utf-8"))
            if "sources" in coverage:
                # The fixtures predate the source names of 0.7.1 (P12 K1).
                fixture["sources"] = ["c01.sv", "tb.sv"]
            self.assertEqual(coverage, fixture, mode)

    def test_tables(self) -> None:
        # The table passes both runs; swapping the conditions of items 0 and 1 fails on the counts.
        swapped = self.changed(lambda t: (t["case_st_0"].update(condition="st == 2'd1"),
                                          t["case_st_1"].update(condition="st == 2'd0")))
        for name, table, status in (("example", self.table(), "CHECKED"), ("swapped", swapped, "FAILED")):
            for mode in ("idle", "drive"):
                with self.subTest(table=name, mode=mode):
                    result = targets.check(table, self.prepared(mode), Path(KIRIMASIM),
                                           self.tree.root / "monitors" / f"{name}-{mode}")
                    self.assertEqual(result.record["status"], status, result.record)


@unittest.skipUnless(KIRIMASIM and os.access(KIRIMASIM, os.X_OK),
                     "未実施: KIRIMASIM に P12 M1 以降の kirimasim を指定すると、実際に監視を加えて確かめます")
class RealMonitors(U3aCase):
    def setUp(self) -> None:
        super().setUp()
        for mode in ("idle", "drive"):
            for name in (f"{mode}.json", f"{mode}-result.json"):
                self.tree.path(f"runs/example-u3/{name}").unlink()
            process = subprocess.run(
                [KIRIMASIM, "--state=4", "--top=tb", "--code-coverage=line,branch",
                 f"--coverage=runs/example-u3/{mode}.json", f"--result=runs/example-u3/{mode}-result.json",
                 "docs/example-u3/fsm_seen.sv", "docs/example-u3/tb.sv", f"+{mode}"],
                cwd=self.tree.root, capture_output=True, text=True, timeout=300)
            self.assertEqual(process.returncode, 0, process.stderr)

    def test_outputs_match_the_fixtures(self) -> None:
        for mode in ("idle", "drive"):
            fixture = json.loads((FIXTURES / f"{mode}.json").read_text(encoding="utf-8"))
            coverage = self.tree.read(f"runs/example-u3/{mode}.json")
            if "sources" in coverage:
                fixture["sources"] = ["docs/example-u3/fsm_seen.sv", "docs/example-u3/tb.sv"]
            self.assertEqual(coverage, fixture, mode)

    def test_tables(self) -> None:
        # The example passes; the swapped and shifted tables do not. The narrowed arm passes every test
        # run (state 10 comes only with en=1): only a checker's search can show it (U3b).
        expected = {"": "CHECKED", "swapped": "FAILED", "shifted": "FAILED", "narrow": "CHECKED"}
        for name, status in expected.items():
            for mode in ("idle", "drive"):
                with self.subTest(table=name or "example", mode=mode):
                    work = self.tree.root / "monitors" / f"{name or 'example'}-{mode}"
                    result = targets.check(self.table(name), self.prepared(mode), Path(KIRIMASIM), work)
                    self.assertEqual(result.record["status"], status, result.record)
                    self.assertEqual(result.record["monitor"]["execution"]["exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
