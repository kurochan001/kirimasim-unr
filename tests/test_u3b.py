"""U3b: search the generated targets of missed lines and branches, and replay on the unchanged DUT.

The plan docs/example-u3/plan.json names the hand-written target table
(``code_targets``). analyze checks the table against the measurement
(U3a), adds a cover per target to a copy of the DUT, lets the checkers
search that copy, and replays each witness on the unchanged DUT with
``--code-coverage``: the point's own count must be 0 up to the witness's
sample and 1 one edge later (spec section 7, acceptance tests C09, C10).

The fakes know the base circuit (tests/fakes): the fork reaches the true
arm and the assignment of state 10 at sample 2, and kirimasim counts the
code points and the monitors on the FSM's samples. With FORK and KIRIMASIM
set (and NATIVE for both checkers), RealSearch runs the real tools.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Any

from support import PLAN as COVER_PLAN
from support import REPO, AnalyzeCase, Run, sha256_file

from kirimasim_unr.replay import CodeGoal, Finding, ReplayRun, check_code_reach_time

EXAMPLE = REPO / "docs" / "example-u3"
FIXTURES = REPO / "tests" / "fixtures" / "u3a"
PLAN = "docs/example-u3/plan.json"
POINTS = ("seen10_branch", "seen10_line", "seen11_branch", "seen11_line")
GOALS = {"seen10_branch": "if_10_true", "seen10_line": "seen10_set", "seen11_branch": "if_11_true",
         "seen11_line": "seen11_set"}


class U3bCase(AnalyzeCase):
    def setUp(self) -> None:
        super().setUp()
        (self.tree.root / "docs" / "example-u3").mkdir(parents=True)
        for name in ("fsm_seen.sv", "tb.sv", "plan.json", "targets.json"):
            shutil.copyfile(EXAMPLE / name, self.tree.root / "docs" / "example-u3" / name)
        runs = self.tree.root / "runs" / "example-u3"
        runs.mkdir(parents=True)
        for name in ("idle.json", "idle-result.json", "drive.json", "drive-result.json"):
            shutil.copyfile(FIXTURES / name, runs / name)
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(backends=list(self.backends)))

    def use_table(self, name: str) -> None:
        shutil.copyfile(FIXTURES / f"targets-{name}.json", self.tree.root / "docs" / "example-u3" / "targets.json")

    def run_analyze(self, *extra: str, out: str = "analyze") -> Run:
        return self.analyze(*extra, out=out, plan=PLAN)

    def results(self, docs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {r["id"]: r for r in docs["report"]["results"]}


class Search(U3bCase):
    def test_require_inspection_for_elaborated_parameters(self) -> None:
        self.tree.edit("docs/example-u3/targets.json", lambda d: d.update(default_parameters={"M": "01"}))
        param = dict(name="M", local=False, kind="value", constType="integral", value={"bin": "01"}, override="none")
        for name, options, expected in (
                ("unavailable", dict(inspect_exit=2), "TARGET_PARAMETERS_UNCONFIRMED"),
                ("missing", {}, "TARGET_PARAMETERS_UNCONFIRMED"),
                ("override", dict(inspect_parameters={"simulation": [dict(param, override="assignment")],
                                                       "dut": [param]}), "TARGET_PARAMETERS_UNCONFIRMED"),
                ("different", dict(inspect_parameters={"simulation": [dict(param, value={"bin": "11"})],
                                                        "dut": [param]}), "PARAMETERS_OVERRIDDEN"),
                ("wrong-width", dict(inspect_parameters={k: [dict(param, value={"bin": "1"})]
                                                         for k in ("simulation", "dut")}), "TARGET_PARAMETERS_UNCONFIRMED"),
                ("defaults", dict(inspect_parameters={k: [param] for k in ("simulation", "dut")}), "WITNESS_REPLAYED")):
            with self.subTest(name=name):
                self.sim_scenario(**options)
                docs = self.assert_analyzed(self.run_analyze(out=name), 4, name)
                self.assertEqual(self.results(docs)["seen10_branch"]["reason"], expected)
                if expected != "WITNESS_REPLAYED":
                    self.assertNotIn("targets", docs["report"]["analysis"])
                    self.assertFalse(docs["report"]["analysis"]["backends"])

    def test_depth_3(self) -> None:
        # C09: the two points of state 10 are reached at sample 2, those of state 11 stay undecided.
        run = self.run_analyze()
        docs = self.assert_analyzed(run, 4)
        self.assertEqual(self.verdicts(docs), {
            "seen10_branch": ("REACHABLE", "WITNESS_REPLAYED"), "seen10_line": ("REACHABLE", "WITNESS_REPLAYED"),
            "seen11_branch": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET"),
            "seen11_line": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET")})
        results = self.results(docs)
        out = self.out()
        for point, goal in GOALS.items():
            self.assertEqual(results[point]["generated_target"]["id"], goal)
            self.assertEqual(results[point]["generated_target"]["label"], f"unr_t_{goal}")
        for point in ("seen10_branch", "seen10_line"):
            record = results[point]["backends"]["informal"]
            self.assertEqual((record["sample"], record["witness"]), (2, "REPLAYED"))
            check = json.loads((out / record["check"] / "check.json").read_text(encoding="utf-8"))
            self.assertEqual(check["reach_time"], {"code_counts": [{"edges": 2, "count": 0},
                                                                   {"edges": 3, "count": 1}]})
            kind = "branch" if point.endswith("branch") else "line"
            for replay in check["replays"]:
                self.assertIn(f"--code-coverage={kind}", replay["execution"]["argv"])
        # The checker searched the monitored copy, kept in the evidence with the table and the monitor run.
        targets = docs["report"]["analysis"]["targets"]
        self.assertEqual((targets["check"]["status"], targets["check"]["counts"]["status"]), ("CHECKED", "CONSISTENT"))
        self.assertEqual(targets["decisions"], {})
        self.assertEqual(targets["model"]["dut"], "evidence/targets/dut.sv")
        monitored = (out / "evidence" / "targets" / "dut.sv").read_text(encoding="utf-8")
        self.assertIn("unr_t_if_10_true: cover property", monitored)
        self.assertEqual((out / "evidence" / "targets" / "table.json").read_bytes(),
                         (EXAMPLE / "targets.json").read_bytes())
        self.assertIn({"role": "code-targets", "path": "targets.json", "sha256": sha256_file(EXAMPLE / "targets.json")},
                      docs["manifest"]["inputs"])
        launches = self.launches(self.fork_log)
        self.assertEqual(len(launches), 1)
        self.assertTrue(launches[0][2].endswith("evidence/targets/dut.sv"), launches[0])
        # The replays ran on the unchanged DUT.
        replay = out / results["seen10_line"]["backends"]["informal"]["check"] / "replay" / "replay-3" / "dut.sv"
        self.assertEqual(replay.read_bytes(), (EXAMPLE / "fsm_seen.sv").read_bytes())

    def test_depth_2(self) -> None:
        # C09: at depth 2 nothing is reached.
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(depth=2))
        docs = self.assert_analyzed(self.run_analyze(), 4)
        self.assertEqual({v for v, _ in self.verdicts(docs).values()}, {"INCONCLUSIVE"})

    def test_without_a_table(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc.pop("code_targets"))
        docs = self.assert_analyzed(self.run_analyze(), 4)
        self.assertEqual(set(self.verdicts(docs).values()), {("UNSUPPORTED", "NO_FORMAL_TARGET")})
        self.assertEqual(self.launches(self.fork_log), [])
        self.assertNotIn("targets", docs["report"]["analysis"])

    def test_point_missing_from_the_table(self) -> None:
        def without(doc: dict) -> None:
            doc["targets"] = [t for t in doc["targets"] if t["id"] != "seen11_set"]
        table = self.tree.root / "docs" / "example-u3" / "targets.json"
        document = json.loads(table.read_text(encoding="utf-8"))
        without(document)
        table.write_text(json.dumps(document), encoding="utf-8")
        docs = self.assert_analyzed(self.run_analyze(), 4)
        self.assertEqual(self.verdicts(docs)["seen11_line"], ("UNSUPPORTED", "NO_FORMAL_TARGET"))
        self.assertIn("対応表", self.results(docs)["seen11_line"]["message"])
        self.assertEqual(self.verdicts(docs)["seen10_line"], ("REACHABLE", "WITNESS_REPLAYED"))

    def test_regress_manifest(self) -> None:
        (self.tree.root / "out").mkdir()
        run = self.analyze("--regress-out", "out", out="analyze", plan=PLAN)
        self.assert_analyzed(run, 4)
        manifest = json.loads((self.out() / "formal.json").read_text(encoding="utf-8"))
        checks = {c["name"]: c for c in manifest["checks"]}
        self.assertEqual(checks["seen10_line"]["status"], "reached")
        self.assertTrue((self.tree.root / "out" / checks["seen10_line"]["trace"]).is_file())
        self.assertEqual(checks["seen11_line"]["status"], "unknown")


class WrongTables(U3bCase):
    def test_shifted(self) -> None:
        # C08 in analyze: the shifted ordinals take the whole statement out; the line is still searched.
        self.use_table("shifted")
        docs = self.assert_analyzed(self.run_analyze(), 2)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen10_branch"], ("MAPPING_ERROR", "ARM_MISMATCH"))
        self.assertEqual(verdicts["seen10_line"], ("REACHABLE", "WITNESS_REPLAYED"))
        self.assertEqual(self.results(docs)["seen10_branch"]["evidence"], ["evidence/targets/"])

    def test_swapped(self) -> None:
        # The idle run tells the swapped directions: the assignment leaves its parent arm at every edge
        # (its structure monitor holds), and the counts take every branch target.
        self.use_table("swapped")
        docs = self.assert_analyzed(self.run_analyze(), 2)
        self.assertEqual(self.verdicts(docs), {
            "seen10_branch": ("MAPPING_ERROR", "DECISION_VIOLATED"), "seen10_line": ("MAPPING_ERROR", "DECISION_VIOLATED"),
            "seen11_branch": ("MAPPING_ERROR", "TARGET_COUNT_MISMATCH"),
            "seen11_line": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET")})

    def test_narrow(self) -> None:
        # C06: the narrowed arm passes the test runs. The checker reaches the statement's monitor (the arms
        # miss state 10 with en=0) and the assignment's (it leaves its narrowed parent arm there).
        self.use_table("narrow")
        self.fork_scenario(covered={"unr_x_if_10": 2, "unr_x_seen10_set": 2})
        docs = self.assert_analyzed(self.run_analyze(), 2)
        verdicts = self.verdicts(docs)
        # The witness of the assignment replays, but the statement's targets are unusable all the same.
        self.assertEqual(verdicts["seen10_branch"], ("MAPPING_ERROR", "DECISION_VIOLATED"))
        self.assertEqual(verdicts["seen10_line"], ("MAPPING_ERROR", "DECISION_VIOLATED"))
        self.assertEqual(self.results(docs)["seen10_line"]["backends"]["informal"]["witness"], "REPLAYED")
        decision = self.results(docs)["seen10_branch"]["decision"]
        self.assertEqual([(d["backend"], d["label"], d["sample"]) for d in decision],
                         [("informal", "unr_x_if_10", 2), ("informal", "unr_x_seen10_set", 2)])
        self.assertTrue((self.out() / decision[0]["vcd"]).is_file())
        decisions = docs["report"]["analysis"]["targets"]["decisions"]
        self.assertEqual(decisions["if_10"] + decisions["seen10_set"], decision)

    def test_parent_monitor_alone(self) -> None:
        # Only the assignment's monitor is reached: the parent's whole statement goes with it.
        self.fork_scenario(covered={"unr_x_seen10_set": 2})
        docs = self.assert_analyzed(self.run_analyze(), 2)
        verdicts = self.verdicts(docs)
        for point in ("seen10_branch", "seen10_line"):
            self.assertEqual(verdicts[point], ("MAPPING_ERROR", "DECISION_VIOLATED"))
        self.assertEqual(verdicts["seen11_line"][0], "INCONCLUSIVE")

    def test_for_another_design(self) -> None:
        table = self.tree.root / "docs" / "example-u3" / "targets.json"
        document = json.loads(table.read_text(encoding="utf-8"))
        document["source_sha256"] = "0" * 64
        table.write_text(json.dumps(document), encoding="utf-8")
        run = self.run_analyze()
        self.assertEqual(run.code, 2, run.stderr)
        self.assertIn("source_sha256", run.stderr)
        self.assertFalse(self.out().exists())
        self.assertEqual(self.launches(self.fork_log), [])


class Replay(U3bCase):
    def test_reach_time_shifted(self) -> None:
        # C10: the point already counts at the second edge, one before the witness's sample.
        self.sim_scenario(code_count_by_edges={"2": {"line:12:20:0": 1}})
        docs = self.assert_analyzed(self.run_analyze(), 3)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen10_line"], ("ERROR", "REACH_TIME_MISMATCH"))
        self.assertEqual(verdicts["seen10_branch"], ("REACHABLE", "WITNESS_REPLAYED"))

    def test_ambiguous_point(self) -> None:
        # C10: two rows of the replay match the point (another file number); the mapping is not unique.
        self.sim_scenario(code_duplicate="branch:12:5:0")
        docs = self.assert_analyzed(self.run_analyze(), 2)
        self.assertEqual(self.verdicts(docs)["seen10_branch"], ("MAPPING_ERROR", "REPLAY_POINT_AMBIGUOUS"))

    def test_other_arm(self) -> None:
        self.sim_scenario(code_arm={"branch:12:5:0": "false"})
        docs = self.assert_analyzed(self.run_analyze(), 2)
        self.assertEqual(self.verdicts(docs)["seen10_branch"], ("MAPPING_ERROR", "REPLAY_ARM_MISMATCH"))

    def test_monitor_missing_from_the_report(self) -> None:
        self.fork_scenario(property_patch={"unr_x_if_11": None})
        docs = self.assert_analyzed(self.run_analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "PROPERTY_INVENTORY_MISMATCH")})


class Mixed(AnalyzeCase):
    """The example's covers and its if (en) statement in one plan, with a table for fsm.sv.

    The covers go on as in U1 (acceptance tests, U3b: the verdicts of the
    named covers stay), and the missed code points are searched in the same
    run of each checker, the monitored copy of fsm.sv.
    """

    backends = ("informal", "native")
    expected = {
        "state_10": ("REACHABLE", "WITNESS_REPLAYED"), "state_11": ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"),
        "if_en_true": ("REACHABLE", "WITNESS_REPLAYED"), "if_en_false": ("NOT_RUN", "ALREADY_HIT"),
        "hi_update": ("REACHABLE", "WITNESS_REPLAYED"), "lo_update": ("REACHABLE", "WITNESS_REPLAYED"),
    }

    def setUp(self) -> None:
        super().setUp()
        for path in sorted((REPO / "tests" / "fixtures" / "u3").glob("*.json")):
            shutil.copyfile(path, self.tree.runs / path.name)
        self.tree.path(COVER_PLAN).write_text((REPO / "docs" / "example" / "plan-code.json").read_text(
            encoding="utf-8"), encoding="utf-8")
        shutil.copyfile(REPO / "tests" / "fixtures" / "u3b" / "targets-fsm.json",
                        self.tree.path("docs/example/targets-code.json"))
        self.tree.edit(COVER_PLAN, lambda doc: doc.update(code_targets="targets-code.json"))
        self.set_formal(backends=list(self.backends))

    def test_covers_and_code_points(self) -> None:
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), self.expected)
        results = {r["id"]: r for r in docs["report"]["results"]}
        # The code points are reached at sample 0 (en=1 at the first edge), the cover at sample 2.
        for point in ("if_en_true", "hi_update", "lo_update"):
            for name, record in results[point]["backends"].items():
                self.assertEqual((record["sample"], record["witness"]), (0, "REPLAYED"), (point, name))
        self.assertEqual(results["state_10"]["backends"]["informal"]["sample"], 2)
        self.assertNotIn("generated_target", results["state_10"])
        # One search per checker, on the monitored copy.
        for log in (self.fork_log, self.native_log):
            launches = self.launches(log)
            self.assertEqual(len(launches), 1)
            self.assertTrue(launches[0][2].endswith("evidence/targets/dut.sv"), launches[0])


def run_of(edges: int, rows: list[dict[str, Any]]) -> ReplayRun:
    run = ReplayRun(edges, Path("."))
    run.coverage = {"code": {"points": rows}}
    return run


class ReachTime(unittest.TestCase):
    goal = CodeGoal("line", "", 12, 20, 0, "", ("line",))

    def row(self, count: int, **change: Any) -> dict[str, Any]:
        return {"kind": "line", "instance": "kirimasim_unr_replay.dut", "source": [0, 12, 20], "ordinal": 0,
                "arm": "", "count": count, **change}

    def check(self, *runs: ReplayRun, sample: int) -> Any:
        return check_code_reach_time(list(runs), "kirimasim_unr_replay", self.goal, sample)

    def test_first_count(self) -> None:
        self.assertEqual(self.check(run_of(2, [self.row(0)]), run_of(3, [self.row(1)]), sample=2),
                         {"code_counts": [{"edges": 2, "count": 0}, {"edges": 3, "count": 1}]})
        self.assertEqual(self.check(run_of(1, [self.row(1)]), sample=0),
                         {"code_counts": [{"edges": 1, "count": 1}]})

    def test_wrong_time(self) -> None:
        for cut, full in ((1, 2), (0, 0), (0, 2)):
            with self.subTest(cut=cut, full=full):
                with self.assertRaises(Finding) as caught:
                    self.check(run_of(2, [self.row(cut)]), run_of(3, [self.row(full)]), sample=2)
                self.assertEqual((caught.exception.verdict, caught.exception.reason), ("ERROR", "REACH_TIME_MISMATCH"))

    def test_mapping(self) -> None:
        cases = {
            "REPLAY_POINT_NOT_FOUND": [self.row(1, ordinal=1)],
            "REPLAY_POINT_AMBIGUOUS": [self.row(1), self.row(1, source=[1, 12, 20])],
            "REPLAY_ARM_MISMATCH": [self.row(1, arm="true")],
        }
        for reason, rows in cases.items():
            with self.subTest(reason):
                with self.assertRaises(Finding) as caught:
                    self.check(run_of(1, rows), sample=0)
                self.assertEqual((caught.exception.verdict, caught.exception.reason), ("MAPPING_ERROR", reason))
        # A point of another instance does not count.
        with self.assertRaises(Finding) as caught:
            self.check(run_of(1, [self.row(1, instance="kirimasim_unr_replay")]), sample=0)
        self.assertEqual(caught.exception.reason, "REPLAY_POINT_NOT_FOUND")


FORK = os.environ.get("FORK", "")
NATIVE = os.environ.get("NATIVE", "")
KIRIMASIM = os.environ.get("KIRIMASIM", "")


def available(*paths: str) -> bool:
    return all(p and os.access(p, os.X_OK) for p in paths)


@unittest.skipUnless(available(FORK, KIRIMASIM),
                     "未実施: FORK と KIRIMASIM（P12 M1 以降）を指定すると、実際のツールで探索と再生を確かめます")
class RealSearch(U3bCase):
    def setUp(self) -> None:
        super().setUp()
        self.extra_env.update(FORK=FORK, KIRIMASIM=KIRIMASIM, NATIVE=NATIVE)
        for mode in ("idle", "drive"):
            process = subprocess.run(
                [KIRIMASIM, "--state=4", "--top=tb", "--code-coverage=line,branch",
                 f"--coverage=runs/example-u3/{mode}.json", f"--result=runs/example-u3/{mode}-result.json",
                 "docs/example-u3/fsm_seen.sv", "docs/example-u3/tb.sv", f"+{mode}"],
                cwd=self.tree.root, capture_output=True, text=True, timeout=300)
            self.assertEqual(process.returncode, 0, process.stderr)

    def search(self, depth: int, backends: list[str], table: str = "") -> dict[str, Any]:
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(depth=depth, backends=backends))
        if table:
            self.use_table(table)
        name = f"d{depth}-{'-'.join(backends)}-{table or 'example'}"
        run = self.run_analyze(out=name)
        return self.assert_analyzed(run, 2 if table else 4, name=name)

    def backend_sets(self) -> list[list[str]]:
        return [["informal"], ["informal", "native"]] if available(NATIVE) else [["informal"]]

    def test_c09(self) -> None:
        for backends in self.backend_sets():
            with self.subTest(backends=backends):
                docs = self.search(2, backends)
                self.assertEqual({v for v, _ in self.verdicts(docs).values()}, {"INCONCLUSIVE"})
                docs = self.search(3, backends)
                verdicts = self.verdicts(docs)
                for point in ("seen10_branch", "seen10_line"):
                    self.assertEqual(verdicts[point], ("REACHABLE", "WITNESS_REPLAYED"))
                    for name, record in self.results(docs)[point]["backends"].items():
                        self.assertEqual((record["sample"], record["witness"]), (2, "REPLAYED"), name)
                for point in ("seen11_branch", "seen11_line"):
                    self.assertEqual(verdicts[point][0], "INCONCLUSIVE")

    def test_narrow(self) -> None:
        docs = self.search(3, self.backend_sets()[-1], "narrow")
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen10_branch"], ("MAPPING_ERROR", "DECISION_VIOLATED"))
        self.assertEqual(verdicts["seen10_line"], ("MAPPING_ERROR", "DECISION_VIOLATED"))
        labels = {d["label"] for d in self.results(docs)["seen10_branch"]["decision"]}
        self.assertEqual(labels, {"unr_x_if_10", "unr_x_seen10_set"})


@unittest.skipUnless(available(FORK, KIRIMASIM),
                     "未実施: FORK と KIRIMASIM（P12 M1 以降）を指定すると、cover と行・分岐を混ぜた計画を実際のツールで確かめます")
class RealMixed(Mixed):
    def setUp(self) -> None:
        super().setUp()
        self.extra_env.update(FORK=FORK, KIRIMASIM=KIRIMASIM, NATIVE=NATIVE)
        if not available(NATIVE):
            self.set_formal(backends=["informal"])
        for mode in ("idle", "drive"):
            process = subprocess.run(
                [KIRIMASIM, "--state=4", "--top=tb", "--code-coverage=line,branch",
                 f"--coverage=runs/example/{mode}-code.json", f"--result=runs/example/{mode}-code-result.json",
                 "docs/example/fsm.sv", "docs/example/tb.sv", f"+{mode}"],
                cwd=self.tree.root, capture_output=True, text=True, timeout=300)
            self.assertEqual(process.returncode, 0, process.stderr)

    def test_covers_and_code_points(self) -> None:
        docs = self.assert_analyzed(self.analyze(), 4)
        verdicts = self.verdicts(docs)
        self.assertEqual({k: v for k, v in verdicts.items() if k != "state_11"},
                         {k: v for k, v in self.expected.items() if k != "state_11"})
        self.assertEqual(verdicts["state_11"][0], "INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
