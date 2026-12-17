"""Keep assertion trigger diagnostics separate from findings and coverage decisions."""

import json
import os
from pathlib import Path
import unittest

from common_rtl import SharedRTL
from support import AnalyzeCase

TRACE = [{"en": 1, "hi": 0, "lo": 0}, {"en": 1, "hi": 0, "lo": 1}]
REACHED = dict(status="REACHED", reason="witness", checked_samples=2, sample=0, completion_sample=1, trace=TRACE)
MISS = dict(status="NOT_REACHED", reason="bound_exhausted", checked_samples=4)


def assertion(item):
    return dict(id="ap_guard", kind="assert", status="BOUNDED_SAFE", reason="bound_exhausted",
                checked_samples=4, antecedent=item)


class Antecedents(AnalyzeCase):
    backends = ("native",)

    def setUp(self):
        super().setUp()
        self.set_formal(depth=4, native_antecedents=True)

    def test_optional_and_separate(self):
        self.set_formal(native_budget={}, native_antecedents=False)
        ordinary = self.assert_analyzed(self.analyze(out="ordinary"), 4, "ordinary")
        previous = ordinary["report"]["analysis"]["backends"]["native"]
        self.assertNotIn("antecedents", previous)
        self.set_formal(native_antecedents=True)
        self.native_scenario(extra_properties=[assertion(REACHED), dict(assertion(MISS), id="ap_other")])
        current = self.assert_analyzed(self.analyze(), 4)
        analysis = current["report"]["analysis"]
        detail = analysis["backends"]["native"]
        self.assertNotEqual(previous["evidence"], detail["evidence"])
        self.assertEqual(self.verdicts(current), self.verdicts(ordinary))
        self.assertEqual(analysis["findings"], [])
        self.assertEqual(detail["antecedents"], {"ap_guard": {k: v for k, v in REACHED.items() if k != "trace"},
                                                  "ap_other": MISS})
        invocation = json.loads((self.out("analyze") / detail["evidence"] / "invocation.json").read_bytes())
        self.assertIn("--antecedents", invocation["execution"]["argv"])

    def test_timeout_only_in_the_second_pass(self):
        self.set_formal(native_budget={"total_timeout_s": 1})
        item = dict(status="INCONCLUSIVE", reason="total_timeout", checked_samples=1)
        self.native_scenario(extra_properties=[assertion(item)])
        docs = self.assert_analyzed(self.analyze(), 4)
        detail = docs["report"]["analysis"]["backends"]["native"]
        self.assertNotIn("stop_reason", detail)
        self.assertEqual(detail["antecedents"]["ap_guard"], item)
        self.assertEqual(self.verdicts(docs)["state_10"][0], "REACHABLE")

    def test_invalid_diagnostics(self):
        for i, item in enumerate((None, {}, dict(REACHED, sample=True), dict(REACHED, status="FAILED"),
                                  dict(REACHED, completion_sample=4, checked_samples=5, trace=TRACE * 2 + TRACE[:1]),
                                  dict(REACHED, sample=2), dict(REACHED, checked_samples=1),
                                  dict(REACHED, trace=TRACE[:1]), dict(REACHED, trace=[{}, {}]),
                                  dict(REACHED, reason="unknown"), dict(MISS, trace=[]), dict(MISS, checked_samples=3),
                                  dict(status="INCONCLUSIVE", reason="total_timeout", checked_samples=0))):
            with self.subTest(diagnostic=item):
                self.native_scenario(extra_properties=[assertion(item)])
                docs = self.assert_analyzed(self.analyze(out=str(i)), 3, str(i))
                self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})

    def test_failure_can_precede_sequence_completion(self):
        failure = dict(assertion(MISS), status="FAILED", sample=1, reason="witness", checked_samples=2, trace=TRACE)
        self.native_scenario(extra_properties=[failure])
        docs = self.assert_analyzed(self.analyze(), 4)
        analysis = docs["report"]["analysis"]
        self.assertEqual([f["sample"] for f in analysis["findings"]], [1])
        self.assertEqual(analysis["backends"]["native"]["antecedents"]["ap_guard"], MISS)

    def test_cover_cannot_report_a_trigger(self):
        self.native_scenario(property_patch={"cp_11": {"antecedent": MISS}})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})

    def test_plan_requires_native_and_a_boolean(self):
        for fields in (dict(native_antecedents=1), dict(native_antecedents=True, backends=["informal"])):
            self.set_formal(**fields)
            self.assert_rejected(self.analyze(), 2, "native_antecedents", out="analyze")


DESIGN = """`timescale 1ns/1ps
module demo(input logic clk, rst_n, en);
  logic at_start = 1'b1;
  logic q;
  always_ff @(posedge clk) begin
    at_start <= 1'b0;
    if (!rst_n) q <= 1'b0;
    else q <= en;
  end
  as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
  as_pulse: assume property (@(posedge clk) en |=> !en);
  ap_early: assert property (@(posedge clk) rst_n |-> !at_start);
  ap_late: assert property (@(posedge clk) rst_n && en |=> $rose(q));
  ap_inactive: assert property (@(posedge clk) rst_n && en && q |=> !q);
  ap_plain: assert property (@(posedge clk) !rst_n || !at_start);
  cp_hi: cover property (@(posedge clk) rst_n && q);
endmodule
"""

CASES = """
import json, oracle, vacuity
cases = []
for name, (top, flags) in vacuity.CASES.items():
    cases.append(dict(name=name, top=top, flags=flags, depth=vacuity.DEPTH,
                      inputs={k: oracle.width(top, k) for k in oracle.INPUTS[top]},
                      goals=oracle.COVERS[top], labels=oracle.ASSERTS[top],
                      assumptions=oracle.assumptions(flags),
                      inactive=sorted(vacuity.vacuous_labels(top, flags))))
print(json.dumps(cases))
"""

TRIGGERS = """
import json, sys, vacuity
top, flags = vacuity.CASES[sys.argv[1]]
print(json.dumps(sorted(k for k, row in json.load(sys.stdin).items() if k in vacuity.triggers(top, flags, row))))
"""


@unittest.skipUnless(all(os.access(os.environ.get(k, ""), os.X_OK) for k in ("KIRIMASIM", "NATIVE_ANTECEDENTS")),
                     "KIRIMASIM と --antecedents 対応の NATIVE_ANTECEDENTS を指定")
class RealTriggers(SharedRTL):
    @unittest.skipUnless((Path(os.environ.get("FORMAL_TESTS", "")) / "vacuity.py").is_file(),
                         "FORMAL_TESTS に vacuity.py のある版を指定")
    def test_common_controls(self):
        cases = self.reference(CASES)
        self.assertTrue({"queue1_ok", "queue3_ok", "lite0_ok", "burst_ok"} <= {c["name"] for c in cases})
        for case in cases:
            with self.subTest(name=case["name"]):
                self.control(**case)

    def control(self, name, top, flags, depth, inputs, goals, labels, assumptions, inactive):
        plan = self.measure(top, self.source(top, flags), inputs, goals, depth)
        roles = {k: "reset" if k == "as_initial_reset" else "environment" for k in assumptions}
        plan["formal"].update(native_antecedents=True, backends=["native"],
                              assumptions=assumptions, assumption_roles=roles)
        self.extra_env = {"NATIVE": os.environ["NATIVE_ANTECEDENTS"]}
        (self.tree.root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run = self.run_unr("analyze", "plan.json", "--out", f"out/{name}", "--rerun-baseline")
        locked = "HOLD_RESET" in flags
        self.assertEqual(run.code, 4 if locked else 0, run.stdout + run.stderr)
        docs = self.documents(name)
        self.assertEqual(docs["review"]["candidates"], [])
        self.assertEqual(docs["report"]["analysis"]["findings"], [])
        reasons = {r["reason"] for r in docs["report"]["results"]}
        self.assertEqual(reasons, {"NOT_REACHED_WITHIN_DEPTH" if locked else "WITNESS_REPLAYED"})
        detail = docs["report"]["analysis"]["backends"]["native"]
        diagnostics = detail["antecedents"]
        self.assertEqual(set(diagnostics), set(labels))
        evidence = self.out(name) / detail["evidence"] / "native/report.json"
        properties = {p["id"]: p for p in json.loads(evidence.read_bytes())["properties"]}
        states = {}
        for label, item in diagnostics.items():
            if label in inactive:
                self.assertEqual(item, dict(MISS, checked_samples=depth))
            else:
                self.assertEqual(item["status"], "REACHED")
                self.assertEqual(item["completion_sample"], item["sample"] + 1)
                states[label] = properties[label]["antecedent"]["trace"][item["sample"]]
        self.assertEqual(self.reference(TRIGGERS, name, data=states), sorted(set(labels) - set(inactive)))

    def test_temporal_assumption_and_rose(self):
        plan = self.measure("demo", DESIGN, {"rst_n": 1, "en": 1}, ["cp_hi"], 5)
        plan["formal"].update(native_antecedents=True, backends=["native"],
                              assumptions=["as_initial_reset", "as_pulse"],
                              assumption_roles={"as_initial_reset": "reset", "as_pulse": "environment"})
        self.extra_env = {"NATIVE": os.environ["NATIVE_ANTECEDENTS"]}
        (self.tree.root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run = self.run_unr("analyze", "plan.json", "--out", "out/trigger", "--rerun-baseline")
        self.assertEqual(run.code, 0, run.stdout + run.stderr)
        report = self.documents("trigger")["report"]
        native = report["results"][0]["backends"]["native"]
        self.assertEqual((native["sample"], native["witness"]), (2, "REPLAYED"))
        self.assertEqual(report["analysis"]["findings"], [])
        diagnostics = report["analysis"]["backends"]["native"]["antecedents"]
        self.assertEqual(set(diagnostics), {"ap_early", "ap_late", "ap_inactive"})
        for name, end in (("ap_early", 1), ("ap_late", 2)):
            self.assertEqual(diagnostics[name], dict(status="REACHED", reason="witness", sample=1,
                                                     completion_sample=end, checked_samples=end + 1))
        self.assertEqual(diagnostics["ap_inactive"], dict(MISS, checked_samples=5))
