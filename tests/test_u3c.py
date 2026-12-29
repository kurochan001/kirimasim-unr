"""U3c: prove the generated targets of missed lines and branches (route A), and anchor them to the points.

The plan docs/example-u3/plan-proof.json adds a proof, and the drive run as
a second run for the table's counts (``code_target_runs``), to the U3b plan.
The shell proves the monitored copy of the DUT. A code point is UNREACHABLE
only when its target's certificate and those of the structure monitors from
its statement up to a root statement (condition 1'b1) are checked, and the
table's counts were matched on two runs or more (spec section 7, acceptance
tests C11, C12).

The fake shell answers like the real one for the base circuit: the targets of
state 11 and every structure monitor (unr_x_) unreachable, every other
target covered. With FORK, KIRIMASIM and PROOF_TOOLS set, Real runs the real
tools.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Any

from support import PLAN as COVER_PLAN
from support import REPO, sha256_file
from test_u2b import ProofCase
from test_u3b import EXAMPLE, U3bCase

PLAN = "docs/example-u3/plan-proof.json"
FIXTURES = REPO / "tests" / "fixtures" / "u3c"
CHECKED = ("UNREACHABLE", "CERTIFICATE_CHECKED")
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
NOT_ANCHORED = ("INCONCLUSIVE", "MAPPING_NOT_PROVEN")
EXPECTED = {"seen10_branch": REACHED, "seen10_line": REACHED, "seen11_branch": CHECKED, "seen11_line": CHECKED}


class U3cCase(U3bCase, ProofCase):
    def setUp(self) -> None:
        super().setUp()
        shutil.copyfile(EXAMPLE / "plan-proof.json", self.tree.root / PLAN)
        self.tree.edit(PLAN, lambda doc: (doc["formal"].update(backends=list(self.backends)),
                                          doc["proof"].update(timeout_s=5)))

    def run_analyze(self, *extra: str, out: str = "analyze") -> Any:
        return self.analyze(*extra, out=out, plan=PLAN)

    def use_fixture(self, name: str) -> None:
        shutil.copyfile(FIXTURES / name, self.tree.root / "docs" / "example-u3" / "targets.json")

    def edit_table(self, change: Any) -> None:
        path = self.tree.root / "docs" / "example-u3" / "targets.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        change(document)
        path.write_text(json.dumps(document, indent=2), encoding="utf-8")

    def edit_target(self, target_id: str, **fields: Any) -> None:
        def change(document: dict) -> None:
            for target in document["targets"]:
                if target["id"] == target_id:
                    for key, value in fields.items():
                        if value is None:
                            target.pop(key, None)
                        else:
                            target[key] = value
        self.edit_table(change)

    def repeat_idle(self, runs: Path) -> None:
        """The idle run again, as runs/example-u3/idle2*.json: the same counts under another name."""
        shutil.copyfile(runs / "idle.json", runs / "idle2.json")
        text = (runs / "idle-result.json").read_text(encoding="utf-8")
        (runs / "idle2-result.json").write_text(
            text.replace("idle.json", "idle2.json").replace("idle-result.json", "idle2-result.json"), encoding="utf-8")

    def candidates(self, docs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {c["id"]: c for c in docs["review"]["candidates"]}


class Proven(U3cCase):
    def test_c11(self) -> None:
        # C11: the two points of state 10 reached, the two of state 11 proven unreachable, both candidates.
        before = self.tree.snapshot()
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 0)
        self.assertEqual(self.verdicts(docs), EXPECTED)
        out = self.out()
        candidates = self.candidates(docs)
        self.assertEqual(list(candidates), ["seen11_branch", "seen11_line"])
        table_sha = sha256_file(self.tree.root / "docs" / "example-u3" / "targets.json")
        for point, (goal, ordinal, arm, source, chain) in {
                "seen11_branch": ("if_11_true", 0, "true", [0, 13, 5], ["if_11"]),
                "seen11_line": ("seen11_set", 0, "", [0, 13, 19], ["seen11_set", "if_11"])}.items():
            candidate = candidates[point]
            self.assertEqual(candidate["review"], "PENDING")
            # The original point: the instance, its place, ordinal and direction.
            draft = candidate["exclude_draft"]
            self.assertEqual((draft["kind"], draft["point"], draft["source"], draft["ordinal"], draft["arm"]),
                             (point.rpartition("_")[2], "tb.dut", source, ordinal, arm))
            self.assertEqual(candidate["target"]["id"], goal)
            self.assertEqual(candidate["table"]["sha256"], table_sha)
            self.assertEqual(candidate["table"]["generator"], {"name": "hand-written", "version": "example-u3"})
            self.assertEqual(candidate["table"]["count_runs"], ["../../runs/example-u3/idle-result.json",
                                                                "../../runs/example-u3/drive-result.json"])
            structure = candidate["structure"]
            self.assertEqual((structure["chain"], structure["root_condition"], structure["anchored"]),
                             (chain, "1'b1", True))
            self.assertEqual(set(structure["monitors"].values()), {"PROVEN"})
            self.assertIn("生成器を信頼", candidate["checked_scope"])
            paths = [e["path"] for e in candidate["evidence"]]
            self.assertIn("evidence/targets/table.json", paths)
            self.assertIn("evidence/targets/dut.sv", paths)
            for item in candidate["evidence"]:
                self.assertEqual(item["sha256"], sha256_file(out / item["path"]), item["path"])
            # The certificates of the target and of every monitor on the chain.
            self.assertEqual(sum(p.endswith(".cert.aig") for p in paths), 1 + len(chain))
        # One proof of the monitored copy, the same copy the checkers searched.
        launches = self.launches(self.shell_log)
        self.assertEqual(len(launches), 1)
        proof = docs["report"]["analysis"]["proof"]
        self.assertEqual(set(proof["structure"].values()), {"PROVEN"})
        dut = (out / proof["run"]["evidence"] / "dut.sv").read_bytes()
        self.assertEqual(dut, (out / "evidence" / "targets" / "dut.sv").read_bytes())
        self.assertIn(b"unr_x_seen11_set: cover property", dut)
        # The table's counts on both runs, the second run's monitors kept beside the first.
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual(check["runs"], 2)
        self.assertEqual([r["counts"]["status"] for r in check["more_runs"]], ["CONSISTENT"])
        self.assertTrue((out / "evidence" / "targets" / "monitors-2" / "coverage.json").is_file())
        roles = [i["role"] for i in docs["manifest"]["inputs"]]
        self.assertEqual(roles[-2:], ["code-target-result", "code-target-coverage"])
        self.assertEqual(self.tree.snapshot(), before)

    def test_c11_unchecked_certificates(self) -> None:
        # C11: without a certificate to check, the targets of state 11 stay undecided.
        self.shell_scenario(no_certificate=["unr_t_if_11_true", "unr_t_seen11_set"])
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 4)
        verdicts = self.verdicts(docs)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual(verdicts[point], ("INCONCLUSIVE", "NO_CERTIFICATE"))

    def test_without_the_baseline_rerun(self) -> None:
        # C12 with P13: proven, but no candidate.
        docs = self.assert_proved(self.run_analyze(), 0)
        self.assertEqual(self.verdicts(docs), EXPECTED)
        self.assertEqual(docs["review"]["candidates"], [])
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual([w["code"] for w in self.results(docs)[point]["withheld"]], ["BASELINE_NOT_RERUN"])

    def test_four_state_gap(self) -> None:
        # C12 with P14: a free input of the model that is not a port of the DUT.
        self.shell_scenario(free_inputs=["informal_x_0"])
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 0)
        self.assertEqual(self.verdicts(docs), EXPECTED)
        self.assertEqual(docs["review"]["candidates"], [])
        self.assertIn("FOUR_STATE_GAP", [w["code"] for w in self.results(docs)["seen11_line"]["withheld"]])

    def test_waveform_against_the_invariant(self) -> None:
        # C12 with P15: the baseline goes through hi = lo = 1, which the invariants exclude.
        self.sim_scenario(baseline_flip=[{"sample": 1, "signal": "hi", "value": "1"},
                                         {"sample": 1, "signal": "lo", "value": "1"}])
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 3)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual(self.verdicts(docs)[point], ("DISAGREEMENT", "INVARIANT_AGAINST_SIMULATION"))
        self.assertEqual(docs["review"]["candidates"], [])


class Anchoring(U3cCase):
    def test_one_run(self) -> None:
        # The counts on the plan's run alone: the spec asks for several runs (U3a). Proven, but not anchored.
        self.tree.edit(PLAN, lambda doc: doc.pop("code_target_runs"))
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 4)
        for point in ("seen11_branch", "seen11_line"):
            row = self.results(docs)[point]
            self.assertEqual((row["verdict"], row["reason"]), NOT_ANCHORED)
            self.assertIn("1つの実行", row["message"])
            self.assertEqual(row["proof"]["status"], "unreachable")

    def test_monitor_without_certificate(self) -> None:
        # The statement's monitor has no certificate: neither point under it is anchored.
        self.shell_scenario(no_certificate=["unr_x_if_11"])
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 4)
        for point in ("seen11_branch", "seen11_line"):
            row = self.results(docs)[point]
            self.assertEqual((row["verdict"], row["reason"]), NOT_ANCHORED)
            self.assertEqual(row["proof"]["structure"]["monitors"]["unr_x_if_11"], "NOT_CHECKED")

    def test_parent_monitor_undecided(self) -> None:
        # Only the assignment's monitor stays open: the branch point keeps its proof.
        self.shell_scenario(statuses={"unr_x_seen11_set": "undetermined"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["seen11_line"], NOT_ANCHORED)
        self.assertEqual(self.verdicts(docs)["seen11_branch"], CHECKED)
        self.assertEqual(list(self.candidates(docs)), ["seen11_branch"])

    def test_without_parent(self) -> None:
        # The assignment without its parent arm is its own root, and its condition is not 1'b1.
        self.edit_target("seen11_set", parent=None)
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        row = self.results(docs)["seen11_line"]
        self.assertEqual((row["verdict"], row["reason"]), NOT_ANCHORED)
        self.assertIn("1'b1", row["message"])
        self.assertEqual(row["proof"]["structure"]["chain"], ["seen11_set"])
        self.assertEqual(self.verdicts(docs)["seen11_branch"], CHECKED)

    def test_checker_refuses_a_monitor(self) -> None:
        # One refused certificate stops the whole run (U2b), the monitors' included.
        self.checker_scenario(refuse=["unr_x_if_11"])
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 3)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual(self.verdicts(docs)[point], ("ERROR", "CERTIFICATE_INVALID"))

    def test_replay_against_a_target_of_the_kind(self) -> None:
        # A witness of a line target whose replay does not count the point: the generator fails. The line
        # targets are tied to the branch arms by the parent monitors, so the branch points go with them
        # (independent review of U3c, finding 2).
        self.sim_scenario(code_count_by_edges={"3": {"line:12:20:0": 0}})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 3)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen10_line"], ("ERROR", "REACH_TIME_MISMATCH"))
        for point in ("seen11_line", "seen11_branch"):
            self.assertEqual(verdicts[point], NOT_ANCHORED, point)
            self.assertIn("seen10_set", self.results(docs)[point]["message"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_target_reached_by_the_shell_alone(self) -> None:
        # The shell reaches the assignment's target, but no run hits its point and no witness replays:
        # it may carry another point's condition, so no target of the table is anchored (review, finding 1).
        self.tree.edit(PLAN, lambda doc: doc.update(targets=[t for t in doc["targets"] if "11" in t["id"]]))
        self.shell_scenario(statuses={"unr_t_seen11_set": "covered"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen11_line"], ("INCONCLUSIVE", "SHELL_COVERED"))
        self.assertEqual(verdicts["seen11_branch"], NOT_ANCHORED)
        message = self.results(docs)["seen11_branch"]["message"]
        self.assertIn("seen11_set（COVERED）", message)
        self.assertIn("code_target_runs", message)
        self.assertEqual(docs["review"]["candidates"], [])

    def test_unconfirmed_witness_replays_against_the_point(self) -> None:
        # The checker reaches the same target: its replay does not count the point, and the generator fails.
        self.tree.edit(PLAN, lambda doc: doc.update(targets=[t for t in doc["targets"] if "11" in t["id"]]))
        self.fork_scenario(covered={"unr_t_seen11_set": 2})
        self.shell_scenario(statuses={"unr_t_seen11_set": "covered"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 3)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["seen11_line"], ("ERROR", "REACH_TIME_MISMATCH"))
        self.assertEqual(verdicts["seen11_branch"], NOT_ANCHORED)
        self.assertEqual(docs["review"]["candidates"], [])


class FourState(U3cCase):
    def test_x_literal_in_the_dut(self) -> None:
        # A generated condition is two-valued: with an X literal in the DUT, no candidate (review, finding 4).
        dut = self.tree.root / "docs" / "example-u3" / "fsm_seen.sv"
        with open(dut, "a", encoding="utf-8") as handle:
            handle.write("localparam logic UNKNOWN = 1'bx;\n")
        sources = [dut, self.tree.root / "docs" / "example-u3" / "tb.sv"]
        design = hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()
        for name in ("idle.json", "drive.json"):
            self.tree.edit(f"runs/example-u3/{name}", lambda doc: doc.update(design=design))
        self.edit_table(lambda doc: doc.update(source_sha256=sha256_file(dut)))
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 0)
        self.assertEqual(self.verdicts(docs), EXPECTED)
        self.assertEqual(docs["review"]["candidates"], [])
        for point in ("seen11_branch", "seen11_line"):
            withheld = {w["code"]: w["message"] for w in self.results(docs)[point]["withheld"]}
            self.assertIn("'bx", withheld["FOUR_STATE_GAP"])


class Contradictions(U3cCase):
    def test_hit_in_another_run(self) -> None:
        # The drive run (code_target_runs) hits state 10; a wrong proof calls its targets unreachable
        # (independent review of U3c, finding 3).
        self.fork_scenario(covered={"unr_t_if_10_true": None, "unr_t_seen10_set": None})
        self.shell_scenario(statuses={"unr_t_if_10_true": "unreachable", "unr_t_seen10_set": "unreachable"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 3)
        verdicts = self.verdicts(docs)
        for point in ("seen10_branch", "seen10_line"):
            self.assertEqual(verdicts[point], ("DISAGREEMENT", "PROOF_AGAINST_SIMULATION"), point)
        self.assertEqual(docs["review"]["candidates"], [])

    def test_shell_reaches_a_monitor(self) -> None:
        # The shell reaches the statement's monitor with a checked trace: its targets are unusable.
        self.shell_scenario(statuses={"unr_x_if_11": "covered"})
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        for point in ("seen11_branch", "seen11_line"):
            row = self.results(docs)[point]
            self.assertEqual((row["verdict"], row["reason"]), ("MAPPING_ERROR", "DECISION_VIOLATED"))
            self.assertEqual([(d["backend"], d["label"]) for d in row["decision"]], [("proof", "unr_x_if_11")])
        self.assertEqual(self.verdicts(docs)["seen10_line"], REACHED)

    def test_c12_swapped(self) -> None:
        # C12: the targets of states 10 and 11 swapped. The idle run cannot tell, the drive run can.
        self.use_fixture("targets-proof-swapped.json")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        self.assertEqual(set(self.verdicts(docs).values()), {("MAPPING_ERROR", "TARGET_COUNT_MISMATCH")})
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual(check["counts"]["status"], "CONSISTENT")
        self.assertEqual(check["more_runs"][0]["counts"]["status"], "MISMATCH")
        self.assertEqual(self.launches(self.shell_log), [])

    def test_c12_swapped_on_one_run(self) -> None:
        # Without the drive run the swap passes the counts: the replays and the anchoring stop it.
        self.use_fixture("targets-proof-swapped.json")
        self.tree.edit(PLAN, lambda doc: doc.pop("code_target_runs"))
        self.fork_scenario(covered={"unr_t_if_11_true": 2, "unr_t_seen11_set": 2, "unr_t_if_10_true": None,
                                    "unr_t_seen10_set": None})
        self.shell_scenario(statuses={"unr_t_if_10_true": "unreachable", "unr_t_seen10_set": "unreachable",
                                      "unr_t_if_11_true": "covered", "unr_t_seen11_set": "covered"})
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 3)
        verdicts = self.verdicts(docs)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual(verdicts[point], ("ERROR", "REACH_TIME_MISMATCH"))
        for point in ("seen10_branch", "seen10_line"):
            self.assertEqual(verdicts[point], NOT_ANCHORED)

    def test_c12_swapped_on_a_repeated_run(self) -> None:
        # Two runs with the same counts, only the points of state 10 selected: the targets of state 11 carry
        # reachable conditions that nothing confirms (review of U3c, finding 1).
        self.use_fixture("targets-proof-swapped.json")
        runs = self.tree.root / "runs" / "example-u3"
        self.repeat_idle(runs)
        self.tree.edit(PLAN, lambda doc: doc.update(
            targets=[t for t in doc["targets"] if "10" in t["id"]],
            code_target_runs=[{"result": "../../runs/example-u3/idle2-result.json",
                               "coverage": "../../runs/example-u3/idle2.json"}]))
        self.fork_scenario(covered={"unr_t_if_11_true": 2, "unr_t_seen11_set": 2, "unr_t_if_10_true": None,
                                    "unr_t_seen10_set": None})
        self.shell_scenario(statuses={"unr_t_if_10_true": "unreachable", "unr_t_seen10_set": "unreachable",
                                      "unr_t_if_11_true": "covered", "unr_t_seen11_set": "covered"})
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 4)
        for point in ("seen10_branch", "seen10_line"):
            self.assertEqual(self.verdicts(docs)[point], NOT_ANCHORED, point)
            self.assertIn("if_11_true（COVERED）", self.results(docs)[point]["message"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_hit_target_proven_unreachable(self) -> None:
        # A target whose point the test hit must not be unreachable (U2b rule 1): a finding and a notice.
        self.shell_scenario(statuses={"unr_t_if_11_false": "unreachable"})
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 3)
        findings = docs["report"]["analysis"]["findings"]
        self.assertIn("unr_t_if_11_false", json.dumps(findings))
        self.assertEqual(docs["review"]["candidates"], [])


class Changes(U3cCase):
    """C12: a new generator version, a changed target or other definitions never reuse the proof."""

    def first(self) -> dict[str, Any]:
        return self.assert_proved(self.run_analyze("--rerun-baseline", out="first"), 0, "first")

    def assert_new_proof(self, first: dict[str, Any], second: dict[str, Any]) -> None:
        old, new = self.candidates(first), self.candidates(second)
        self.assertEqual(list(new), ["seen11_branch", "seen11_line"])
        for point in new:
            self.assertNotEqual(old[point]["run_key"], new[point]["run_key"])
            self.assertNotEqual(old[point]["evidence"][0]["path"], new[point]["evidence"][0]["path"])
            self.assertNotEqual(old[point]["table"]["sha256"], new[point]["table"]["sha256"])
        self.assertEqual(len(self.launches(self.shell_log)), 2)

    def test_generator_version(self) -> None:
        first = self.first()
        self.edit_table(lambda doc: doc["generator"].update(version="example-u3-2"))
        second = self.assert_proved(self.run_analyze("--rerun-baseline", out="second"), 0, "second")
        self.assert_new_proof(first, second)
        self.assertEqual(self.candidates(second)["seen11_line"]["table"]["generator"]["version"], "example-u3-2")

    def test_target(self) -> None:
        first = self.first()
        self.edit_target("seen11_set", condition="lo && hi")
        second = self.assert_proved(self.run_analyze("--rerun-baseline", out="second"), 0, "second")
        self.assert_new_proof(first, second)
        self.assertEqual(self.candidates(second)["seen11_line"]["target"]["condition"], "lo && hi")
        model = second["report"]["analysis"]["targets"]["model"]["sha256"]
        self.assertNotEqual(first["report"]["analysis"]["targets"]["model"]["sha256"], model)

    def test_definitions(self) -> None:
        # A table for the toggle definitions against a run of lines and branches: generate it again.
        self.edit_table(lambda doc: doc.update(definitions="code-2"))
        run = self.run_analyze("--rerun-baseline")
        self.assertEqual(run.code, 2, run.stdout + run.stderr)
        self.assertIn("測定定義", run.stderr)
        self.assertFalse(self.out().exists())


class Plans(U3cCase):
    def test_runs_without_a_table(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc.pop("code_targets"))
        run = self.run_analyze()
        self.assertEqual(run.code, 2)
        self.assertIn("code_targets がない計画", run.stderr)

    def test_run_of_another_design(self) -> None:
        self.tree.edit("runs/example-u3/drive.json", lambda doc: doc.update(design="0" * 64))
        run = self.run_analyze()
        self.assertEqual(run.code, 2)
        self.assertIn("違う設計", run.stderr)

    def test_same_file_twice(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc["code_target_runs"][0].update(
            result="../../runs/example-u3/idle-result.json"))
        run = self.run_analyze()
        self.assertEqual(run.code, 2)
        self.assertIn("同じファイル", run.stderr)


class Assumptions(ProofCase):
    """C12 with P08: the example's own cover cp_10 is the required behaviour, the code points of fsm.sv beside it."""

    def setUp(self) -> None:
        super().setUp()
        for path in sorted((REPO / "tests" / "fixtures" / "u3").glob("*.json")):
            shutil.copyfile(path, self.tree.runs / path.name)
        self.tree.path(COVER_PLAN).write_text((REPO / "docs" / "example" / "plan-code.json").read_text(
            encoding="utf-8"), encoding="utf-8")
        shutil.copyfile(REPO / "tests" / "fixtures" / "u3b" / "targets-fsm.json",
                        self.tree.path("docs/example/targets-code.json"))
        en_low = "as_en_low: assume property (@(posedge clk) !en);\n"
        with open(self.tree.path("docs/example/fsm.sv"), "a", encoding="utf-8") as handle:
            handle.write(en_low)
        sources = [self.tree.path("docs/example/fsm.sv"), self.tree.path("docs/example/tb.sv")]
        design = hashlib.sha256(b"".join(p.read_bytes() for p in sources)).hexdigest()
        for name in ("idle-code.json", "drive-code.json"):
            self.tree.edit(f"runs/example/{name}", lambda doc: doc.update(design=design))
        dut_sha = sha256_file(self.tree.path("docs/example/fsm.sv"))
        self.tree.edit("docs/example/targets-code.json", lambda doc: doc.update(source_sha256=dut_sha))

        def change(doc: dict) -> None:
            doc.update(code_targets="targets-code.json", proof={"routes": ["certificate"], "timeout_s": 5},
                       code_target_runs=[{"result": "../../runs/example/drive-code-result.json",
                                          "coverage": "../../runs/example/drive-code.json"}])
            doc["formal"].update(assumptions=["as_en_low"], assumption_roles={"as_en_low": "environment"},
                                 required=["cp_10"], backends=["informal"])
        self.tree.edit(COVER_PLAN, change)
        undecided = {"status": "INCONCLUSIVE", "sample": None, "vcd": None}
        self.fork_scenario(report_patch={"assumptions": ["as_en_low"]},
                           property_patch={"cp_10": undecided},
                           covered={"unr_t_if_en_true": None, "unr_t_hi_update": None, "unr_t_lo_update": None})

    def test_p08_overconstrained(self) -> None:
        unreachable = {label: "unreachable" for label in
                       ("cp_10", "unr_t_if_en_true", "unr_t_hi_update", "unr_t_lo_update")}
        self.shell_scenario(statuses=unreachable, disabled_statuses={label: "covered" for label in unreachable})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 3)
        overconstrained = ("INCONSISTENT", "OVERCONSTRAINED")
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts["state_10"], overconstrained)
        # The drive run of code_target_runs hit the code points against the proof: a disagreement outranks.
        # (The fake simulator does not check the assumption; the real one would refuse the drive run.)
        for point in ("if_en_true", "hi_update", "lo_update"):
            self.assertEqual(verdicts[point], ("DISAGREEMENT", "PROOF_AGAINST_SIMULATION"), point)
        self.assertEqual(docs["review"]["candidates"], [])
        self.assertEqual(docs["report"]["analysis"]["proof"]["required"], {"cp_10": "UNREACHABLE"})


@unittest.skipUnless(os.environ.get("FORK") and os.environ.get("KIRIMASIM") and os.environ.get("PROOF_TOOLS"),
                     "FORK、KIRIMASIM、PROOF_TOOLS を指定したときだけ実ツールで確かめます")
class Real(U3cCase):
    """C11 and C12 with the real fork, upstream shell, checkers and kirimasim."""

    def setUp(self) -> None:
        super().setUp()
        for name in ("FORK", "NATIVE", "KIRIMASIM", "PROOF_TOOLS"):
            if os.environ.get(name):
                self.extra_env[name] = os.environ[name]
            else:
                self.extra_env.pop(name, None)
        backends = ["informal", "native"] if os.environ.get("NATIVE") else ["informal"]
        self.tree.edit(PLAN, lambda doc: (doc["formal"].update(backends=backends),
                                          doc["proof"].update(timeout_s=60)))

    def generate(self, root: Path, top: str) -> None:
        result = subprocess.run([os.environ["UNR_TARGETS"], top, "clk", f"{top}.sv"], cwd=root,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        # Only replace the hand-written table in the test's temporary tree.
        (root / "targets.json").write_bytes(result.stdout)

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11(self) -> None:
        self.generate(self.tree.root / "docs/example-u3", "fsm_seen")
        self.check_c11()

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_bitwise(self) -> None:
        self.rewrite(("!hi && lo;", "~hi & lo;"), ("!hi && !lo;", "~(hi | lo);"),
                     seen10=("hi && !lo", "(hi ^ lo) & hi"), seen11=("hi && lo", "~(~hi | ~lo)"))
        self.check_c11()

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_default_mask(self) -> None:
        from test_target_producer import extended_producer
        if not extended_producer():
            self.skipTest("unr-targets 0.2 以降")
        self.use_vectors()
        self.rewrite(("module fsm_seen(", "module fsm_seen #(parameter logic [1:0] MASK = 2'd3)("),
                     ("logic hi = 1'b0;", "logic [1:0] s = 2'd0;"),
                     ("logic lo = 1'b0;", "wire last = s == 2'd2;"),
                     ("hi <= !hi && lo;", "if (last) s <= 0;"), ("lo <= !hi && !lo;", "else s <= s + 1;"),
                     seen10=("hi && !lo", "last"), seen11=("hi && lo", "(s & MASK) == MASK"))
        self.check_c11(bad="s[1] & s[0]")

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_bit_select(self) -> None:
        # The two registers as one vector, declared in both directions: {hi, lo} is the value of s.
        self.use_vectors()
        self.rewrite(("logic hi = 1'b0;", "logic [1:0] s = 2'd0;"), ("  logic lo = 1'b0;", ""),
                     ("hi <= !hi && lo;", "case (s) 2'd0: s <= 2'd1; 2'd1: s <= 2'd2;"),
                     ("lo <= !hi && !lo;", "default: s <= 2'd0; endcase"),
                     seen10=("hi && !lo", "s[1] && !s[0]"), seen11=("hi && lo", "s[1] & s[0]"))
        self.check_c11(bad="s[1] & s[0]")
        # The bits change places with the bounds. The invariant is not compared with the waves for an
        # ascending range (spec PR-02), so the proven points are held back.
        self.rewrite(("[1:0]", "[0:1]"), seen10=("s[1] && !s[0]", "s[0] && !s[1]"),
                     seen11=("s[1] & s[0]", "s[0] & s[1]"))
        docs = self.assert_proved(self.run_analyze("--rerun-baseline", out="ascending"), 0, "ascending")
        self.assertEqual(self.verdicts(docs), EXPECTED)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual([w["code"] for w in self.results(docs)[point]["withheld"]], ["FOUR_STATE_GAP"])
        self.assertEqual(self.candidates(docs), {})

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_counter(self) -> None:
        # The state as a counter that skips 3, first upward and then downward.
        self.use_vectors()
        self.rewrite(("logic hi = 1'b0;", "logic [1:0] s = 2'd0;"), ("  logic lo = 1'b0;", ""),
                     ("hi <= !hi && lo;", "if (s == 2'd2) s <= 2'd0;"), ("lo <= !hi && !lo;", "else s <= s + 2'd1;"),
                     seen10=("hi && !lo", "s == 2'd2"), seen11=("hi && lo", "s == 2'd3"))
        self.check_c11(bad="s[1] & s[0]")
        self.rewrite(("if (s == 2'd2) s <= 2'd0;", "if (s == 2'd0) s <= 2'd2;"), ("s + 2'd1;", "s - 1;"))
        self.check_c11(bad="s[1] & s[0]", out="downward")

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_shift_register(self) -> None:
        # The state shifted left, 01 entering after 00: as a concatenation, and as a shift with a cleared state.
        self.use_vectors()
        self.rewrite(("logic hi = 1'b0;", "logic [1:0] s = 2'd0;"), ("  logic lo = 1'b0;", ""),
                     ("hi <= !hi && lo;", ""), ("lo <= !hi && !lo;", "s <= {s[0], ~|s};"),
                     seen10=("hi && !lo", "s[1] && !s[0]"), seen11=("hi && lo", "s[1] && s[0]"))
        self.check_c11(bad="s[1] & s[0]")
        # The native checker refuses shifts, so only the fork searches.
        self.tree.edit(PLAN, lambda doc: doc["formal"].update(backends=["informal"]))
        self.rewrite(("s <= {s[0], ~|s};", "if (s[1]) s <= '0; else s <= (s << 1) | 2'(s == 2'd0);"))
        self.check_c11(bad="s[1] & s[0]", out="shift")

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_named_states(self) -> None:
        # The states as constants, and the decision of seen10 in a continuous assignment with ?:.
        self.use_vectors()
        self.rewrite(("logic hi = 1'b0;", "localparam logic [1:0] S0 = 2'd0, S1 = 2'd1, S2 = 2'd2, S3 = 2'd3;"),
                     ("logic lo = 1'b0;", "logic [1:0] s = S0; wire last; assign last = s[0] ? 1'b0 : s[1];"),
                     ("hi <= !hi && lo;", "case (s) S0: s <= S1; S1: s <= S2;"),
                     ("lo <= !hi && !lo;", "default: s <= S0; endcase"),
                     seen10=("hi && !lo", "last"), seen11=("hi && lo", "s == S3"))
        self.check_c11(bad="s[1] & s[0]")

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_comparisons(self) -> None:
        self.use_vectors()
        self.rewrite(("logic hi = 1'b0;", "logic [1:0] s = 0;"), ("  logic lo = 1'b0;", ""),
                     ("hi <= !hi && lo;", "if (s >= 2'd2) s <= 0;"), ("lo <= !hi && !lo;", "else s <= s + 1;"),
                     seen10=("hi && !lo", "s > 2'd1 && ~&s"), seen11=("hi && lo", "&s[1:0] && s != 0"))
        self.check_c11(bad="s[1] & s[0]")

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_enum(self) -> None:
        self.use_vectors()
        self.rewrite(("logic hi = 1'b0;", "typedef enum logic [1:0] {S0, S1, S2, S3} state_t;"),
                     ("logic lo = 1'b0;", "state_t s = S0;"),
                     ("hi <= !hi && lo;", "case (s) S0: s <= S1; S1: s <= S2;"),
                     ("lo <= !hi && !lo;", "default: s <= S0; endcase"),
                     seen10=("hi && !lo", "s == S2"), seen11=("hi && lo", "s > S2"))
        self.check_c11(bad="s[1] & s[0]")

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c11_two_processes(self) -> None:
        # The next state in always_comb. Its statements are measured, but have no target.
        self.use_vectors()
        block = "always_comb begin n = s; if (en) case (s) S0: n = S1; S1: n = S2; default: n = S0; endcase end"
        self.rewrite(("logic hi = 1'b0;", "typedef enum logic [1:0] {S0, S1, S2, S3} state_t; state_t s = S0, n;"),
                     ("logic lo = 1'b0;", block),
                     ("hi <= !hi && lo;", "s <= n;"), ("      lo <= !hi && !lo;\n", "\n"),
                     seen10=("hi && !lo", "s == S2"), seen11=("hi && lo", "s == S3 && n == S0 || n == S3"))
        self.tree.edit(PLAN, lambda doc: doc["targets"].append(
            {**doc["targets"][0], "id": "next_state", "kind": "line", "ordinal": 0, "arm": "",
             "source": [0, 3, len("  ") + block.index("n = S1") + 1]}))
        docs = self.assert_proved(self.run_analyze("--rerun-baseline"), 4)
        verdicts = self.verdicts(docs)
        self.assertEqual(verdicts.pop("next_state"), ("UNSUPPORTED", "NO_FORMAL_TARGET"))
        self.assertEqual(verdicts, EXPECTED)

    def use_vectors(self) -> None:
        if not os.environ.get("NATIVE_VECTORS"):
            self.tree.edit(PLAN, lambda doc: doc["formal"].update(backends=["informal"]))
        else:
            self.extra_env["NATIVE"] = os.environ["NATIVE_VECTORS"]

    def rewrite(self, *replacements: tuple[str, str], **decisions: tuple[str, str]) -> None:
        """Rewrite the DUT with a decision of the same meaning, measure it again and generate its table."""
        folder = "docs/example-u3"
        dut = self.tree.root / folder / "fsm_seen.sv"
        text = dut.read_text(encoding="utf-8")
        moved = {f"{name}_line": len(new) - len(old) for name, (old, new) in decisions.items()}
        for old, new in (*replacements, *((f"if ({old})", f"if ({new})") for old, new in decisions.values())):
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        dut.write_text(text, encoding="utf-8")

        def move(doc: dict) -> None:
            for target in doc["targets"]:
                target["source"][2] += moved.get(target["id"], 0)

        self.tree.edit(PLAN, move)
        self.generate(dut.parent, "fsm_seen")
        for mode in ("idle", "drive"):
            out = f"runs/example-u3/{mode}"
            run = subprocess.run([os.environ["KIRIMASIM"], "--state=4", "--top=tb", "--code-coverage=line,branch",
                                  f"--coverage={out}.json", f"--result={out}-result.json",
                                  f"{folder}/fsm_seen.sv", f"{folder}/tb.sv", f"+{mode}"],
                                 cwd=self.tree.root, capture_output=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_c11(self) -> None:
        self.check_c11()

    def check_c11(self, bad: str = "lo & hi", out: str = "analyze") -> None:
        docs = self.assert_proved(self.run_analyze("--rerun-baseline", out=out), 0, out)
        self.assertEqual(self.verdicts(docs), EXPECTED)
        candidates = self.candidates(docs)
        self.assertEqual(list(candidates), ["seen11_branch", "seen11_line"])
        for candidate in candidates.values():
            self.assertTrue(candidate["structure"]["anchored"])
            self.assertEqual(candidate["invariant"]["bad"], bad)
            self.assertEqual(candidate["simulation_check"]["state"], "CONSISTENT")
        self.assertEqual(set(docs["report"]["analysis"]["proof"]["structure"].values()), {"PROVEN"})

    def test_c11_one_run(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc.pop("code_target_runs"))
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 4)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual(self.verdicts(docs)[point], NOT_ANCHORED)

    def test_c12_swapped(self) -> None:
        self.use_fixture("targets-proof-swapped.json")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        self.assertEqual(set(self.verdicts(docs).values()), {("MAPPING_ERROR", "TARGET_COUNT_MISMATCH")})

    def test_c12_swapped_on_one_run(self) -> None:
        self.use_fixture("targets-proof-swapped.json")
        self.tree.edit(PLAN, lambda doc: doc.pop("code_target_runs"))
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 3)
        verdicts = self.verdicts(docs)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual(verdicts[point], ("ERROR", "REACH_TIME_MISMATCH"))
        for point in ("seen10_branch", "seen10_line"):
            self.assertEqual(verdicts[point], NOT_ANCHORED)

    def test_c12_swapped_on_a_repeated_run(self) -> None:
        # The idle run again as the second run: the same counts. The swapped targets of state 11 are reached
        # by the formal but confirmed by nothing, so state 10 is never UNREACHABLE (review of U3c, finding 1).
        self.use_fixture("targets-proof-swapped.json")
        runs = self.tree.root / "runs" / "example-u3"
        self.repeat_idle(runs)
        self.tree.edit(PLAN, lambda doc: doc.update(
            targets=[t for t in doc["targets"] if "10" in t["id"]],
            code_target_runs=[{"result": "../../runs/example-u3/idle2-result.json",
                               "coverage": "../../runs/example-u3/idle2.json"}]))
        run = self.run_analyze("--rerun-baseline")
        docs = self.assert_analyzed(run, run.code)
        self.assertIn(run.code, (3, 4))
        for verdict in self.verdicts(docs).values():
            self.assertNotEqual(verdict[0], "UNREACHABLE")
        self.assertEqual(docs["review"]["candidates"], [])

    def c01(self, change: Any = None) -> Path:
        """tests/fixtures/u3a/c01 in the tree, its table changed by ``change`` (target ID → row)."""
        work = self.tree.root / "c01"
        shutil.copytree(REPO / "tests" / "fixtures" / "u3a" / "c01", work)
        if change is not None:
            document = json.loads((work / "targets.json").read_text(encoding="utf-8"))
            change({row["id"]: row for row in document["targets"]})
            (work / "targets.json").write_text(json.dumps(document, indent=2), encoding="utf-8")
        return work

    def test_c01(self) -> None:
        # C01 through the proof: the nested if under en, the two statements of line 8, and the case with a
        # written default. State 3 never comes: the inner true arm, its assignment, the default and its
        # assignment are proven unreachable and anchored through the case's structure monitor.
        self.c01()
        self.check_c01(["d_set", "case_st"])

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c01(self) -> None:
        self.c01()
        self.check_generated_c01()

    @unittest.skipUnless(os.environ.get("UNR_TARGETS"), "UNR_TARGETS に生成器を指定")
    def test_generated_c01_enum(self) -> None:
        # The default is for the value without a name. The checkers do not assume that it never comes.
        dut = self.c01() / "c01.sv"
        text = dut.read_text(encoding="utf-8")
        for old, new in (("logic [1:0] st = 2'd0;", "typedef enum logic [1:0] {ST_0, ST_1, ST_2} st_t; st_t st = ST_0;"),
                         ("2'd0: st <= 2'd1;", "ST_0: st <= ST_1;"), ("2'd1: st <= 2'd2;", "ST_1: st <= ST_2;"),
                         ("2'd2: st <= 2'd0;", "ST_2: st <= ST_0;")):
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        dut.write_text(text, encoding="utf-8")
        for mode in ("idle", "drive"):
            run = subprocess.run([os.environ["KIRIMASIM"], "--state=4", "--top=tb", "--code-coverage=line,branch",
                                  f"--coverage={mode}.json", f"--result={mode}-result.json", "c01.sv", "tb.sv",
                                  f"+{mode}"], cwd=dut.parent, capture_output=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
        self.check_generated_c01()

    def check_generated_c01(self) -> None:
        self.generate(self.tree.root / "c01", "c01")
        if os.environ.get("NATIVE_VECTORS"):
            self.extra_env["NATIVE"] = os.environ["NATIVE_VECTORS"]
            self.tree.edit("c01/plan.json", lambda d: d["formal"].update(backends=["informal", "native"]))
        docs = self.check_c01(["s13_16", "s9_5"])
        for row in docs["report"]["results"]:
            if row["verdict"] == "REACHABLE":
                for backend in self.tree.read("c01/plan.json")["formal"]["backends"]:
                    detail = row["backends"][backend]
                    self.assertEqual((detail["sample"], detail["witness"]), (0, "REPLAYED"))

    def check_c01(self, chain: list[str]) -> dict:
        docs = self.assert_proved(self.analyze("--rerun-baseline", out="c01-out", plan="c01/plan.json"), 0,
                                  "c01-out")
        self.assertEqual(self.verdicts(docs), {
            "if_en_true": REACHED, "if_st3_line": REACHED, "if_st3_false": REACHED, "if_st3_true": CHECKED,
            "n_line": CHECKED, "case_default": CHECKED, "d_line": CHECKED})
        candidates = self.candidates(docs)
        self.assertEqual(list(candidates), ["if_st3_true", "n_line", "case_default", "d_line"])
        self.assertEqual(candidates["d_line"]["structure"]["chain"], chain)
        self.assertEqual((candidates["case_default"]["exclude_draft"]["ordinal"],
                          candidates["case_default"]["exclude_draft"]["arm"]), (3, "default"))
        self.assertEqual(set(docs["report"]["analysis"]["proof"]["structure"].values()), {"PROVEN"})
        return docs

    def test_c01_swapped_items(self) -> None:
        # The default's condition swapped with item 2's (C07 for a case): the counts fail every branch target,
        # and the statement of item 2 leaves its parent arm in the test, so the targets under the case go too.
        # The line targets pass the counts: a witness of one still replays on the DUT, but nothing is proven.
        self.c01(lambda t: (t["case_st_2"].update(condition=t["case_st_default"]["condition"]),
                            t["case_st_default"].update(condition="st == 2'd2")))
        docs = self.assert_analyzed(self.analyze("--rerun-baseline", out="c01-out", plan="c01/plan.json"), 2,
                                    "c01-out")
        verdicts = self.verdicts(docs)
        for point in ("if_en_true", "if_st3_true", "if_st3_false"):
            self.assertEqual(verdicts[point], ("MAPPING_ERROR", "TARGET_COUNT_MISMATCH"), point)
        for point in ("case_default", "d_line"):
            self.assertEqual(verdicts[point][0], "MAPPING_ERROR", point)
        self.assertEqual(verdicts["if_st3_line"], REACHED)
        self.assertEqual(verdicts["n_line"], NOT_ANCHORED)
        self.assertEqual(docs["review"]["candidates"], [])


if __name__ == "__main__":
    unittest.main()
