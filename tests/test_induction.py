"""N2 complements but never replaces certificate checking or witness replay."""

import unittest

from kirimasim_unr import predicate
from kirimasim_unr.invariant import Aiger, Certificate
from test_u2b import CHECKED, REACHED, ProofCase

ALL = {name: {"status": "UNSAT"} for name in ("initiation", "closure", "exclusion")}
BOTH = ["certificate", "induction"]


class Predicate(unittest.TestCase):
    def test_precedence_and_state_names(self):
        self.assertEqual(predicate.normalize("~a ^ b & c == d || e"), "((!a != (b && (c == d))) || e)")
        self.assertEqual(predicate.normalize("a | b && c"), "((a || b) && c)")
        self.assertEqual(predicate.normalize("1'b1 != a != b"), "((1'b1 != a) != b)")
        for bad in ("", "hi &", "en", "hi ^~ lo", "hi + lo", "()", "(hi", "!" * 256 + "lo"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                predicate.normalize(bad, {"hi", "lo"})


class Projection(unittest.TestCase):
    def setUp(self):
        # State q, input en. Certificate bad = en AND q.
        model = Aiger(2, [2], [(4, 4)], [], [4], [])
        cert = Aiger(3, [2], [(4, 4)], [], [6], [], {6: (2, 4)})
        self.c = Certificate(model, cert, {2: ("en", 0), 4: ("q", 0)}, {"en": 1, "q": 1}, {2: 2, 4: 4})

    def test_quantify_inputs_under_the_model_constraints(self):
        self.assertEqual(predicate.from_certificate(self.c), "!q")
        self.c.model.constraints = [3]  # Only en=0 is legal.
        self.assertEqual(predicate.from_certificate(self.c), "1'b1")
        self.c.model.constraints = [2]
        self.c.links[4] = 5  # Certificate latch is the negation of q.
        self.assertEqual(predicate.from_certificate(self.c), "q")

    def test_unavailable(self):
        with self.assertRaises(ValueError):
            predicate.from_certificate(None)
        self.c.links[4] = None
        with self.assertRaises(ValueError):
            predicate.from_certificate(self.c)
        self.c.links[4] = 4
        self.c.widths["q"] = 2
        with self.assertRaises(ValueError):
            predicate.from_certificate(self.c)

    def test_support_limit(self):
        variables = list(range(2, 24, 2))
        self.c.model.inputs = variables
        self.c.model.latches = []
        self.c.model.constraints = variables
        self.c.bits = {v: ("u" + str(v), 0) for v in variables}
        with self.assertRaisesRegex(ValueError, "10ビット"):
            predicate.from_certificate(self.c)


class NativeInduction(ProofCase):
    def setUp(self):
        super().setUp()
        self.set_proof(routes=BOTH)

    def check_failure(self, reason, code=4, name="analyze", verdict="INCONCLUSIVE"):
        docs = self.assert_proved(self.analyze("--rerun-baseline", out=name), code, name)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED, "state_11": (verdict, reason)})
        self.assertEqual(docs["review"]["candidates"], [])
        self.assertEqual(self.rows(docs)["state_11"]["proof"]["check"], "VALID")

    def test_additional_check_and_hashes(self):
        self.set_proof(invariants={"state_11": "~(hi & lo)"})
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED, "state_11": CHECKED})
        self.assertEqual(self.launches(self.native_log),
                         [["--induct", "cp_11", "--invariant", "~(hi & lo)", "fsm", "dut.sv", "native"]])
        candidate, = docs["review"]["candidates"]
        self.assertEqual(candidate["route"], "certificate")
        self.assertEqual(candidate["helpers"], ["~(hi & lo)"])
        self.assertIn("経路 B", candidate["checked_scope"])
        check = candidate["induction"]
        self.assertEqual(check["checks"], ALL)
        self.assertEqual(check, self.rows(docs)["state_11"]["induction"])
        self.assertIn(check["evidence"] + "native/induction.json", [e["path"] for e in candidate["evidence"]])
        self.assertNotIn("induction", self.rows(docs)["state_10"])

    def test_does_not_promote_missing_certificate(self):
        self.shell_scenario(no_certificate=["cp_11"])
        docs = self.assert_proved(self.analyze("--rerun-baseline"), 4)
        self.assertEqual(self.verdicts(docs)["state_11"], ("INCONCLUSIVE", "NO_CERTIFICATE"))
        self.assertFalse(self.native_log.exists())

    def test_does_not_override_missing_baseline(self):
        docs = self.assert_proved(self.analyze(), 0)
        self.assertEqual(self.rows(docs)["state_11"]["induction"]["status"], "ALL_UNSAT")
        self.assertEqual(docs["review"]["candidates"], [])

    def test_closure_counterexample_is_not_a_witness(self):
        frames = [{"en": 1, "lo": 1, "hi": 0}, {"en": 0, "lo": 0, "hi": 1}]
        checks = dict(ALL, closure={"status": "SAT", "frames": frames})
        self.native_scenario(report_patch={"checks": checks, "status": "CANDIDATE_REJECTED"}, exit_code=1)
        self.check_failure("INVARIANT_REJECTED")

    def test_unknown_and_rejected(self):
        checks = dict(ALL, initiation={"status": "INCONCLUSIVE", "reason": "query_timeout"})
        self.native_scenario(report_patch={"checks": checks, "status": "INCONCLUSIVE"}, exit_code=4)
        self.check_failure("INDUCTION_INCONCLUSIVE")
        self.native_scenario(reject=True)
        self.check_failure("INDUCTION_UNSUPPORTED", name="unsupported", verdict="UNSUPPORTED")

    def test_bad_reports(self):
        self.set_proof(invariants={"state_11": "!(hi && lo)"})
        for i, patch in enumerate((
            {"target": {"kind": "cover", "id": "cp_10"}}, {"assumptions": ["extra"]},
            {"signals": {}}, {"invariant": "1'b1"}, {"checks": {}},
            {"budget": {}}, {"versions": {}},
            {"checks": dict(ALL, exclusion={"status": "UNSAT", "frames": []})},
            {"checks": dict(ALL, closure={"status": "INCONCLUSIVE", "reason": "unknown"})},
        )):
            with self.subTest(patch=patch):
                self.native_scenario(report_patch=patch)
                self.check_failure("INDUCTION_REPORT_INVALID", 3, str(i), "ERROR")
        self.native_scenario(exit_code=1)
        self.check_failure("INDUCTION_REPORT_INVALID", 3, "bad-exit", "ERROR")

    def test_imported_candidate_must_match_the_check(self):
        self.set_proof(import_invariants=True)
        # The fake checker emits !(hi && lo), a different syntax tree from the generated candidate.
        self.check_failure("INDUCTION_REPORT_INVALID", 3, verdict="ERROR")
        self.assertEqual(self.launches(self.native_log)[0][3], "(!hi || !lo)")

    def test_import_without_a_readable_certificate(self):
        self.set_proof(import_invariants=True)
        # The stub certificate checker accepts a malformed symbol table.
        self.shell_scenario(broken_link=True)
        self.check_failure("INVARIANT_UNAVAILABLE")
        self.assertEqual(self.launches(self.native_log), [])

    def test_invalid_import(self):
        for routes, value in ((BOTH, 1), (BOTH, None), (["certificate"], True)):
            self.set_proof(routes=routes, import_invariants=value)
            self.assert_rejected(self.analyze(), 2, "import_invariants", out="analyze")

    def test_invalid_plan(self):
        for routes, key, expr in ((BOTH, "cp_11", "hi"), (BOTH, "state_11", "hi;"),
                                  (["certificate"], "state_11", "lo")):
            with self.subTest(key=key, expr=expr):
                self.set_proof(routes=routes, invariants={key: expr})
                self.assert_rejected(self.analyze(), 2, "proof.invariants", out="analyze")
