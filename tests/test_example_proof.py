"""U2b with the real tools: the examples L0 and L1 through the upstream shell and the pinned checkers.

Runs only when FORK names the fork's kirimasim-formal (with the upstream
shell informal in the same directory), KIRIMASIM names kirimasim 0.6.1 and
PROOF_TOOLS names a directory with Certifaiger, the AIGER tools and Kissat
(docs/notes/u2a-investigation-2026-12-14.ja.md). Otherwise every test is
skipped and reported as not run. The expected classes of L1 come from the
handbook's items.json.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from typing import Any

from support import REPO, ScanCase

FORK = os.environ.get("FORK", "")
KIRIMASIM = os.environ.get("KIRIMASIM", "")
PROOF_TOOLS = os.environ.get("PROOF_TOOLS", "")
NATIVE_INDUCTION = os.environ.get("NATIVE_INDUCTION", "")
READY = bool(FORK and KIRIMASIM and PROOF_TOOLS and os.access(FORK, os.X_OK) and os.access(KIRIMASIM, os.X_OK)
             and os.path.isdir(PROOF_TOOLS))
SKIP_REASON = ("未実施: FORK にフォークの kirimasim-formal、KIRIMASIM に kirimasim 0.6.1、PROOF_TOOLS に証明書の"
               "検査器のディレクトリを指定すると、例題 L0・L1 の証明を実際のツールで確かめます")
CHECKED = ("UNREACHABLE", "CERTIFICATE_CHECKED")
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
L1_RUNS = (("command_unit", "tb_command_unit"), ("guarded_unit", "tb_guarded_unit"),
           ("guarded_unit_functional", "tb_guarded_unit"), ("guarded_unit_overconstrained", "tb_guarded_unit"))


@unittest.skipUnless(READY, SKIP_REASON)
class RealProof(ScanCase):
    fixtures = False

    def setUp(self) -> None:
        super().setUp()
        shutil.copytree(REPO / "docs" / "example-l1", self.tree.root / "docs" / "example-l1")
        (self.tree.root / "runs" / "example-l1").mkdir(parents=True)
        shutil.copyfile(REPO / "docs" / "example" / "plan-proof.json", self.tree.path("docs/example/plan-proof.json"))

    def simulate(self, coverage: str, result: str, *args: str) -> None:
        process = subprocess.run([KIRIMASIM, "--state=4", "--top=tb", f"--coverage={coverage}",
                                  f"--result={result}", *args],
                                 cwd=self.tree.root, capture_output=True, text=True, timeout=300)
        self.assertEqual(process.returncode, 0, process.stderr)

    def analyze(self, plan: str, name: str) -> tuple[int, dict, dict]:
        run = self.run_unr("analyze", plan, "--out", f"out/{name}", "--informal", FORK, "--kirimasim", KIRIMASIM,
                           "--proof-tools", PROOF_TOOLS, "--rerun-baseline")
        self.assertTrue((self.out(name) / "manifest.json").is_file(), run.stderr)
        report = json.loads((self.out(name) / "report.json").read_text(encoding="utf-8"))
        review = json.loads((self.out(name) / "review-candidates.json").read_text(encoding="utf-8"))
        self.assertEqual(report["exit_code"], run.code)
        return run.code, report, review

    @staticmethod
    def verdicts(report: dict) -> dict:
        return {r["id"]: (r["verdict"], r["reason"]) for r in report["results"]}

    def l0(self, name: str) -> tuple[int, dict, dict]:
        self.simulate("runs/example/idle.json", "runs/example/idle-result.json", "docs/example/fsm.sv",
                      "docs/example/tb.sv", "+idle")
        self.tree.edit("docs/example/plan-proof.json", lambda doc: doc["formal"].update(backends=["informal"]))
        return self.analyze("docs/example/plan-proof.json", name)

    def test_p02_l0(self) -> None:
        code, report, review = self.l0("l0")
        self.assertEqual(code, 0)
        self.assertEqual(self.verdicts(report), {"state_10": REACHED, "state_11": CHECKED})
        self.assertEqual([c["id"] for c in review["candidates"]], ["state_11"])
        self.assertEqual(review["candidates"][0]["engine"], "informal-ic3")
        self.assertEqual(review["candidates"][0]["evidence_kind"], "invariant")
        # The invariant read back to RTL names (U2a section 3): the property !(hi && lo) is inductive.
        self.assertEqual(review["candidates"][0]["invariant"]["bad"], "lo & hi")
        # The invariant holds at every clock of the baseline re-run and of the replays of cp_10's witness.
        simulated = review["candidates"][0]["simulation_check"]
        self.assertEqual(simulated["state"], "CONSISTENT")
        self.assertEqual([(w["edges"], w["checked"]) for w in simulated["waves"]][0], (4, 4))

    @unittest.skipUnless(os.access(NATIVE_INDUCTION, os.X_OK), "未実施: NATIVE_INDUCTION に --induct 対応版を指定")
    def test_native_induction(self) -> None:
        self.extra_env = {"NATIVE": NATIVE_INDUCTION}
        plan = "docs/example/plan-proof.json"
        self.tree.edit(plan, lambda doc: doc["proof"]["routes"].append("induction"))
        code, report, review = self.l0("default")
        self.assertEqual(code, 0, report)
        check = review["candidates"][0]["induction"]
        self.assertEqual((check["status"], check["invariant"]), ("ALL_UNSAT", "!(hi && lo)"))
        self.tree.edit(plan, lambda doc: doc["proof"].update(invariants={"state_11": "~(hi & lo)"}))
        code, report, review = self.l0("explicit")
        self.assertEqual(code, 0, report)
        self.assertEqual(review["candidates"][0]["induction"]["invariant"], "!(hi && lo)")
        self.tree.edit(plan, lambda doc: doc["proof"].update(invariants={"state_11": "1'b1"}))
        code, report, review = self.l0("rejected")
        self.assertEqual(code, 4, report)
        self.assertEqual(self.verdicts(report)["state_11"], ("INCONCLUSIVE", "INVARIANT_REJECTED"))
        self.assertEqual(review["candidates"], [])

    @unittest.skipUnless(os.access(NATIVE_INDUCTION, os.X_OK), "未実施: NATIVE_INDUCTION に --induct 対応版を指定")
    def test_p12_helper_must_be_proved(self) -> None:
        # From a hypothetical aux=1, state 00 can go to 11. The actual
        # initialization and transition preserve aux=0, so strengthen P.
        self.extra_env = {"NATIVE": NATIVE_INDUCTION}
        self.tree.edit_text("docs/example/fsm.sv", "logic lo = 1'b0;", "logic lo = 1'b0, aux = 1'b0;")
        self.tree.edit_text("docs/example/fsm.sv", "hi <= !hi && lo;", "hi <= aux || (!hi && lo); aux <= aux;")
        plan = "docs/example/plan-proof.json"
        self.tree.edit(plan, lambda doc: doc["proof"]["routes"].append("induction"))
        code, report, review = self.l0("weak")
        self.assertEqual(code, 4, report)
        self.assertEqual(report["results"][1]["induction"]["checks"]["closure"]["status"], "SAT")
        self.assertEqual(review["candidates"], [])
        self.tree.edit(plan, lambda doc: doc["proof"].update(import_invariants=True))
        code, report, review = self.l0("automatic")
        self.assertEqual(code, 0, report)
        candidate, = review["candidates"]
        self.assertEqual(candidate["induction"]["origin"], "certificate")
        self.assertIn("aux", candidate["induction"]["invariant"])
        self.assertEqual(candidate["induction"]["status"], "ALL_UNSAT")
        helper = "!aux && !(hi && lo)"
        self.tree.edit(plan, lambda doc: doc["proof"].update(invariants={"state_11": helper}))
        code, report, review = self.l0("strong")
        self.assertEqual(code, 0, report)
        candidate, = review["candidates"]
        self.assertEqual(candidate["helpers"], [helper])
        self.assertEqual(candidate["induction"]["origin"], "plan")
        self.assertEqual(candidate["scope"]["assumptions"], [])
        self.assertEqual(candidate["induction"]["status"], "ALL_UNSAT")

    def test_p03_initial_values(self) -> None:
        _, original, _ = self.l0("original")
        keys = {r["id"]: r for r in json.loads((self.out("original") / "points.json").read_text())["points"]}
        # Without the declared initial values the two-valued model may start in 11: the old proof is gone.
        self.tree.edit_text("docs/example/fsm.sv", "logic hi = 1'b0;\n  logic lo = 1'b0;",
                            "logic hi;\n  logic lo;")
        code, report, review = self.l0("free")
        self.assertNotEqual(self.verdicts(report)["state_11"][0], "UNREACHABLE")
        self.assertEqual(review["candidates"], [])
        state_11 = next(r for r in report["results"] if r["id"] == "state_11")
        self.assertEqual(state_11["proof"]["status"], "covered")
        points = json.loads((self.out("free") / "points.json").read_text())["points"]
        self.assertNotEqual(points[1]["model_key"], keys["state_11"]["model_key"])
        self.assertNotEqual(code, 0)

    def test_timed_dut_with_a_proven_assertion(self) -> None:
        # Like formal-tests' machines: both files declare a scale, and the
        # shell can also prove an assertion. Only covers belong in certs/.
        self.tree.edit_text("docs/example/fsm.sv", "module fsm", "`timescale 1ns/1ps\nmodule fsm")
        self.tree.edit_text("docs/example/tb.sv", "module tb", "`timescale 1ns/1ps\nmodule tb")
        self.tree.edit_text("docs/example/fsm.sv", "endmodule",
                            "  ap_safe: assert property (@(posedge clk) !(hi && lo));\nendmodule")
        self.tree.edit("docs/example/plan-proof.json",
                       lambda d: [t["source"].__setitem__(1, t["source"][1]+1) for t in d["targets"]])
        code, report, review = self.l0("timed")
        self.assertEqual(code, 0, self.verdicts(report))
        self.assertEqual(self.verdicts(report), {"state_10": REACHED, "state_11": CHECKED})
        self.assertEqual([c["id"] for c in review["candidates"]], ["state_11"])

    def l1(self, plan: str) -> tuple[int, dict, dict]:
        for name, tb in L1_RUNS:
            self.simulate(f"runs/example-l1/{name}.json", f"runs/example-l1/{name}-result.json",
                          f"docs/example-l1/{name}.sv", f"docs/example-l1/{tb}.sv")
        return self.analyze(f"docs/example-l1/{plan}", plan.removesuffix(".json"))

    def test_l04_command_unit(self) -> None:
        code, report, review = self.l1("plan-command-unit-proof.json")
        self.assertEqual(code, 0)
        verdicts = self.verdicts(report)
        for item in ("cu-line-l26-default", "cu-fsm-arc-default-idle"):
            self.assertEqual(verdicts[item], CHECKED, item)
        self.assertEqual(sum(v == REACHED for v in verdicts.values()), 8)
        self.assertEqual([c["id"] for c in review["candidates"]], ["cu-line-l26-default", "cu-fsm-arc-default-idle"])
        self.assertEqual({c["scope"]["kind"] for c in review["candidates"]}, {"reset"})
        # The states have no initial value; the reset assumption sets them, and the review sees the list.
        self.assertIn("command_unit.state", review["candidates"][0]["uninitialized_states"])
        # The reset sets every one of them: none is X at a clock of the baseline after the reset.
        after = review["candidates"][0]["states_after_reset"]
        self.assertEqual((after["state"], after["x"], after["missing"], after["internal"]), ("CONSISTENT", [], [], []))

    def test_l04_guarded_unit(self) -> None:
        # GU_GUARD needs the helper held<LIMIT in the handbook; IC3 finds it on its own.
        code, report, review = self.l1("plan-guarded-unit-proof.json")
        self.assertEqual(code, 0)
        self.assertEqual(self.verdicts(report), {"gu-deny": REACHED, "gu-stall": REACHED, "gu-guard": CHECKED,
                                                 "gu-test": REACHED})
        self.assertEqual([c["id"] for c in review["candidates"]], ["gu-guard"])
        # The helper IC3 found: held is below 12 once the reset is over. The reset assumption is the constraint.
        shown = review["candidates"][0]["invariant"]
        self.assertTrue(shown["bad"].startswith("(held[3] & held[2] & !at_start)"), shown["bad"])
        self.assertEqual(shown["constraints"], ["!(at_start & rst_n)"])
        # Before the reset the states are X, but !at_start decides the bad output; no clock is left out.
        simulated = review["candidates"][0]["simulation_check"]
        self.assertEqual(simulated["state"], "CONSISTENT")
        self.assertTrue(all(w["checked"] == w["edges"] and "missing" not in w for w in simulated["waves"]))
        # kirimasim inspect: WIDTH is the DUT's own, so the parameters are confirmed beside the declaration.
        inspected = report["analysis"]["inspect"]
        self.assertEqual((inspected["status"], inspected["parameters"]["differences"]), ("CHECKED", []))
        self.assertIn("WIDTH", inspected["parameters"]["names"])
        self.assertEqual(review["candidates"][0]["parameters"], {"overrides": {}, "source": "inspect"})

    def test_i05_parameter_given_in_the_testbench(self) -> None:
        # The same WIDTH by assignment is the same model; another WIDTH changes the ports (formal.inputs).
        tb = self.tree.path("docs/example-l1/tb_guarded_unit.sv")
        original = tb.read_text(encoding="utf-8")
        tb.write_text(original.replace("guarded_unit dut(", "guarded_unit #(.WIDTH(4)) dut("), encoding="utf-8")
        code, report, review = self.l1("plan-guarded-unit-proof.json")
        self.assertEqual(code, 0)
        self.assertEqual(report["analysis"]["inspect"]["parameters"]["overridden"], ["WIDTH"])
        self.assertEqual(report["analysis"]["inspect"]["parameters"]["differences"], [])
        self.assertEqual([c["id"] for c in review["candidates"]], ["gu-guard"])
        tb.write_text(original.replace("guarded_unit dut(", "guarded_unit #(.WIDTH(5)) dut("), encoding="utf-8")
        for name, sources in L1_RUNS:
            if name == "guarded_unit":
                self.simulate(f"runs/example-l1/{name}.json", f"runs/example-l1/{name}-result.json",
                              f"docs/example-l1/{name}.sv", f"docs/example-l1/{sources}.sv")
        run = self.run_unr("analyze", "docs/example-l1/plan-guarded-unit-proof.json", "--out", "out/width5",
                           "--informal", FORK, "--kirimasim", KIRIMASIM, "--proof-tools", PROOF_TOOLS)
        self.assertEqual(run.code, 2, run.stderr)
        self.assertIn("a の幅が 4 で、DUT は 5", run.stderr)
        self.assertFalse(self.out("width5").exists())

    def test_l04_functional_mode(self) -> None:
        code, report, review = self.l1("plan-guarded-unit-functional-proof.json")
        self.assertEqual(code, 0)
        self.assertEqual(self.verdicts(report), {"gu-deny": REACHED, "gu-stall": REACHED, "gu-guard": CHECKED,
                                                 "gu-test": CHECKED})
        self.assertEqual(report["analysis"]["proof"]["required"],
                         {"g_add": "REACHABLE", "g_deny": "REACHABLE", "g_wait": "REACHABLE", "g_stall": "REACHABLE"})
        candidates = {c["id"]: c for c in review["candidates"]}
        self.assertEqual(set(candidates), {"gu-guard", "gu-test"})
        self.assertEqual(candidates["gu-test"]["scope"]["kind"], "environment")
        # GU_TEST depends on the contract: without it the shell covers it.
        self.assertEqual(candidates["gu-test"]["without_environment"]["status"], "covered")
        self.assertEqual(candidates["gu-guard"]["without_environment"]["status"], "unreachable")
        self.assertEqual(candidates["gu-test"]["without_each"]["leans_on"], ["as_functional_mode"])

    def test_each_environment_assumption(self) -> None:
        # A second environment assumption the proofs do not need: GU_TEST leans on the functional mode only.
        self.tree.edit_text("docs/example-l1/guarded_unit_functional.sv", " g_stall: cover",
                            " as_b_small: assume property (@(posedge clk) b != 4'd15);\n g_stall: cover")
        self.tree.edit("docs/example-l1/plan-guarded-unit-functional-proof.json", lambda doc: (
            doc["formal"]["assumptions"].append("as_b_small"),
            doc["formal"]["assumption_roles"].update(as_b_small="environment")))
        code, report, review = self.l1("plan-guarded-unit-functional-proof.json")
        self.assertEqual(code, 0)
        candidates = {c["id"]: c for c in review["candidates"]}
        self.assertEqual(set(candidates), {"gu-guard", "gu-test"})
        self.assertEqual(candidates["gu-test"]["without_each"]["leans_on"], ["as_functional_mode"])
        self.assertEqual({a: r["status"] for a, r in candidates["gu-test"]["without_each"]["runs"].items()},
                         {"as_functional_mode": "covered", "as_b_small": "unreachable"})
        self.assertEqual(candidates["gu-guard"]["without_each"]["leans_on"], [])
        # Reachable points carry the runs but no leans_on (it describes an unreachability).
        self.assertNotIn("leans_on", {r["id"]: r for r in report["results"]}["gu-deny"]["proof"]["without_each"])
        self.assertEqual(set(report["analysis"]["proof"]["without_each"]), {"as_functional_mode", "as_b_small"})

    def test_l05_overconstrained(self) -> None:
        code, report, review = self.l1("plan-guarded-unit-overconstrained.json")
        self.assertEqual(code, 2)
        verdicts = self.verdicts(report)
        self.assertEqual(verdicts["gu-deny"], ("INCONSISTENT", "OVERCONSTRAINED"))
        self.assertEqual(verdicts["gu-guard"], ("INCONSISTENT", "OVERCONSTRAINED"))
        self.assertEqual(report["analysis"]["proof"]["required"]["g_deny"], "UNREACHABLE")
        self.assertEqual(review["candidates"], [])


    def xgap(self, dut: str, tb: str = "tb_xgap", text: str | None = None,
             **formal: Any) -> tuple[int, dict, dict]:
        """A DUT of tests/fixtures/u2b whose cover the two-valued proof misses (spec PR-02), with the idle test.

        ``text`` is the DUT when it is not one of those files.
        """
        shutil.copytree(REPO / "tests" / "fixtures" / "u2b", self.tree.root / "docs" / "xgap")
        if text is not None:
            (self.tree.root / "docs" / "xgap" / f"{dut}.sv").write_text(text, encoding="utf-8")
        (self.tree.root / "runs" / "xgap").mkdir(parents=True)
        self.simulate(f"runs/xgap/{dut}.json", f"runs/xgap/{dut}-result.json", f"docs/xgap/{dut}.sv",
                      f"docs/xgap/{tb}.sv")
        rows = (self.tree.root / "docs" / "xgap" / f"{dut}.sv").read_text(encoding="utf-8").splitlines()
        line = next(n for n, row in enumerate(rows, 1) if "c_flag:" in row)
        plan = {
            "schema": "kirimasim-unr.plan/1",
            "simulation": {"result": f"../../runs/xgap/{dut}-result.json", "coverage": f"../../runs/xgap/{dut}.json",
                           "top": "tb", "instance": "tb.dut", "sources": [f"{dut}.sv", f"{tb}.sv"]},
            "formal": {"top": "xgap", "source": f"{dut}.sv", "clock": "clk", "edge": "posedge",
                       "initial": "declared_or_free", "inputs": [{"name": "en", "width": 1}], "assumptions": [],
                       "depth": 3, "backends": ["informal"], "timeout_s": 60, "assumption_roles": {}, **formal},
            "proof": {"routes": ["certificate"], "timeout_s": 60},
            "targets": [{"id": "flag", "kind": "cover-property", "name": "tb.dut.c_flag", "source": [1, line, 3],
                         "label": "c_flag"}],
        }
        (self.tree.root / "docs" / "xgap" / f"plan-{dut}.json").write_text(json.dumps(plan), encoding="utf-8")
        return self.analyze(f"docs/xgap/plan-{dut}.json", dut)

    def test_four_state_gap(self) -> None:
        # The idle test misses c_flag and the shell proves it unreachable, but kirimasim reaches it with +drive
        # (2026-12-14): an X literal, an undriven signal, a state without an initial value. No candidate.
        expected = {"xgap_literal": ("free_inputs", ["informal_x_0"], "FOUR_STATE_GAP"),
                    "xgap_undriven": ("free_inputs", ["xgap.s_undriven"], "FOUR_STATE_GAP"),
                    "xgap_uninit": ("uninitialized_states", ["xgap.s"], "UNINITIALIZED_STATE")}
        for dut, (field, names, code) in expected.items():
            with self.subTest(dut=dut):
                code_, report, review = self.xgap(dut)
                self.assertEqual(code_, 0)
                self.assertEqual(self.verdicts(report), {"flag": CHECKED})
                row = report["results"][0]
                self.assertEqual(row["proof"][field], names)
                self.assertEqual([w["code"] for w in row["withheld"]], [code])
                self.assertEqual(review["candidates"], [])
                shutil.rmtree(self.tree.root / "docs" / "xgap")
                shutil.rmtree(self.tree.root / "runs" / "xgap")

    def test_model_gap(self) -> None:
        # Known values only, and still the simulator does what the equations exclude (2026-12-23). The idle test
        # misses c_flag, the shell proves it unreachable, and kirimasim reaches it with +drive.
        reached = {
            "loop": ("wire q, b; assign q = en & (b ^ b ^ en); assign b = q;", "q == en", "LOOP"),
            "stale": ("logic q, s = 1'b0; always_ff @(posedge clk) s <= en; always @(en) q = s;", "q == s", "STALE"),
            "never": ("logic q, s = 1'b0; always_ff @(posedge clk) s <= s; always @(*) q = s;", "q || !q || !en",
                      "NEVER_RUN"),
            "order": ("logic a = 1'b0, q = 1'b0, s = 1'b0; always @(posedge clk) q <= a; "
                      "always @(posedge clk) a = en; always_ff @(posedge clk) s <= a;", "q == s", "ORDER"),
            "action": ("logic q = 1'b0; p: cover property (@(posedge clk) en) q = 1'b1;", "!q", "ACTION"),
            "div": ("wire [1:0] q; assign q = 2'd2 / {1'b0, ~en};", "q >= 2'd0", "MAKES_X"),
        }
        kept = {"star": ("logic q, s = 1'b0; always_ff @(posedge clk) s <= en; always @(*) q = s & en;",
                         "q == (s & en)", None)}
        for name, (body, always, kind) in {**reached, **kept}.items():
            with self.subTest(name=name):
                dut = f"xgap_{name}"
                code, report, review = self.xgap(dut, "tb_xgap_time0", text=(
                    f"module xgap(input logic clk, en);\n  logic flag = 1'b0;\n  {body}\n"
                    f"  always_ff @(posedge clk) if ({always}) flag <= flag; else flag <= 1'b1;\n"
                    "  c_flag: cover property (@(posedge clk) flag);\nendmodule\n"))
                self.assertEqual(code, 0)
                self.assertEqual(self.verdicts(report), {"flag": CHECKED})
                self.simulate("runs/xgap/drive.json", "runs/xgap/drive-result.json", f"docs/xgap/{dut}.sv",
                              "docs/xgap/tb_xgap_time0.sv", "+drive")
                drive = json.loads((self.tree.root / "runs/xgap/drive.json").read_text(encoding="utf-8"))
                flag = next(d for d in drive["directives"] if d["name"] == "tb.dut.c_flag")
                self.assertEqual(flag["successes"] > 0, kind is not None)
                self.assertEqual([gap["kind"] for gap in report["analysis"]["elaboration"]["gaps"]][:1],
                                 [kind] if kind else [])
                self.assertEqual([w["code"] for w in report["results"][0].get("withheld", [])],
                                 ["FOUR_STATE_GAP"] if kind else [])
                self.assertEqual(len(review["candidates"]), 0 if kind else 1)
                shutil.rmtree(self.tree.root / "docs" / "xgap")
                shutil.rmtree(self.tree.root / "runs" / "xgap")

    def test_register_the_reset_leaves_x(self) -> None:
        # With the reset assumption, s is free in the model and X in the simulation: the reset never sets it,
        # and the test loads it only late. The idle test misses c_flag, the shell proves it, and kirimasim
        # reaches it with +drive (2026-12-14). Reading the last clock only would have let it through.
        code, report, review = self.xgap(
            "xgap_reset", "tb_xgap_reset", inputs=[{"name": "rst_n", "width": 1}, {"name": "en", "width": 1},
                                                   {"name": "ld", "width": 1}],
            assumptions=["as_reset"], assumption_roles={"as_reset": "reset"}, required=["c_run"], depth=4)
        self.assertEqual(code, 0)
        self.assertEqual(self.verdicts(report), {"flag": CHECKED})
        row = report["results"][0]
        self.assertEqual(row["proof"]["uninitialized_states"], ["xgap.flag", "xgap.s", "xgap.t"])
        after = row["proof"]["states_after_reset"]
        self.assertEqual((after["state"], after["x"], after["missing"], after["internal"]),
                         ("X_AFTER_RESET", ["xgap.s"], [], []))
        self.assertLess(after["first_x"]["xgap.s"], after["last_edge"])  # Loaded before the end.
        # Nothing else holds it back: the invariant holds on every clock, and the model has no free input.
        self.assertEqual(row["proof"]["simulation"]["state"], "CONSISTENT")
        self.assertEqual(row["proof"]["free_inputs"], [])
        self.assertEqual([w["code"] for w in row["withheld"]], ["UNINITIALIZED_STATE"])
        self.assertEqual(review["candidates"], [])

    def test_history_of_a_property(self) -> None:
        # Issue #6: the register InFormal makes for an assertion does not hold back a cover that has nothing to
        # do with it. One that an assumption reads does, also where two-valued logic would cancel it out: that
        # InFormal writes such a term into the model unsimplified is what makes the check safe.
        assertion = "  ap_f: assert property (@(posedge clk) rst_n && en |=> flag || !flag);\n"
        assume = "  as_p: assume property (@(posedge clk) {});\n"
        reads = assume.format("!at_start && $past(en) |-> (en || !en)")
        cases = {
            "assertion": (assertion, []),
            "assumption": (reads, ["as_p"]),
            "cancelled": (assume.format("!at_start |-> (($past(en) ^ $past(en)) == 1'b0)"), ["as_p"]),
            "shared": ("  ap_p: assert property (@(posedge clk) !at_start && $past(en) |-> (flag || !flag));\n" + reads,
                       ["as_p"]),
        }
        for name, (extra, more) in cases.items():
            with self.subTest(name=name):
                code, report, review = self.xgap(f"xgap_{name}", "tb_xgap_reset", text=(
                    "module xgap(input logic clk, rst_n, en, ld);\n  logic at_start = 1'b1;\n  logic flag;\n"
                    "  always_ff @(posedge clk) at_start <= 1'b0;\n"
                    "  always_ff @(posedge clk) if (!rst_n) flag <= 1'b0; else if (ld && !ld) flag <= 1'b1;\n"
                    "  as_reset: assume property (@(posedge clk) !at_start || !rst_n);\n" + extra +
                    "  c_run: cover property (@(posedge clk) !at_start && rst_n);\n"
                    "  c_flag: cover property (@(posedge clk) !at_start && rst_n && flag);\nendmodule\n"),
                    inputs=[{"name": n, "width": 1} for n in ("rst_n", "en", "ld")],
                    assumptions=["as_reset", *more],
                    assumption_roles={"as_reset": "reset", **{label: "environment" for label in more}},
                    required=["c_run"], depth=4)
                self.assertEqual((code, self.verdicts(report)), (0, {"flag": CHECKED}))
                proof = report["results"][0]["proof"]
                past = [n for n in proof["uninitialized_states"] if n.startswith("informal_past_")]
                self.assertEqual(proof["uninitialized_states"], sorted(["xgap.flag", *past]))
                self.assertTrue(past)
                held = sorted(set(past) - set(proof["unrelated_states"]))
                self.assertEqual(proof["states_after_reset"]["internal"], held)
                self.assertEqual(len(held), len(more))
                self.assertEqual([w["code"] for w in report["results"][0].get("withheld", [])],
                                 ["UNINITIALIZED_STATE"] if more else [])
                self.assertEqual([c["id"] for c in review["candidates"]], [] if more else ["flag"])
                shutil.rmtree(self.tree.root / "docs" / "xgap")
                shutil.rmtree(self.tree.root / "runs" / "xgap")


if __name__ == "__main__":
    unittest.main()
