"""N1. Validate reported coverage of the search bound, including partial runs."""

import json

from support import AnalyzeCase


class NativeBudget(AnalyzeCase):
    backends = ("native",)

    def setUp(self):
        super().setUp()
        self.set_formal(depth=4, native_budget={})

    def test_budget_and_keys(self):
        self.set_formal(backends=["native", "informal"])
        first = self.assert_analyzed(self.analyze(), 4)
        summary = first["report"]["analysis"]["backends"]
        self.assertEqual(summary["native"]["internal_budget"], {"query_timeout_ms": 3000, "total_timeout_s": None})
        self.assertEqual(summary["native"]["versions"]["z3"], "fake")
        self.assertEqual(self.launches(self.native_log)[0][4:], ["--details", "--query-timeout-ms", "3000"])
        self.assertEqual(len(self.launches(self.fork_log)[0]), 4)
        limits = {"query_timeout_ms": 27, "total_timeout_s": 8}
        self.set_formal(native_budget=limits)
        second = self.assert_analyzed(self.analyze(out="second"), 4, "second")
        old, new = [d["report"]["analysis"]["backends"] for d in (first, second)]
        self.assertEqual(old["informal"]["evidence"], new["informal"]["evidence"])
        self.assertNotEqual(old["native"]["evidence"], new["native"]["evidence"])
        invocation = self.out("second") / new["native"]["evidence"] / "invocation.json"
        info = json.loads(invocation.read_bytes())
        self.assertEqual(info["internal_budget"], limits)
        self.assertEqual(info["execution"]["argv"][5:],
                         ["--details", "--query-timeout-ms", "27", "--total-timeout-s", "8"])
        hit, miss = [r["backends"]["native"] for r in second["report"]["results"]]
        self.assertEqual((hit["reason"], hit["checked_samples"]), ("witness", 3))
        self.assertEqual((miss["reason"], miss["checked_samples"]), ("bound_exhausted", 4))

    def test_total_timeout_keeps_an_earlier_witness(self):
        self.set_formal(native_budget={"total_timeout_s": 1})
        self.native_scenario(report_patch={"stop_reason": "total_timeout"},
                             property_patch={"cp_11": dict(status="INCONCLUSIVE", checked_samples=3,
                                                           reason="total_timeout")})
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": ("REACHABLE", "WITNESS_REPLAYED"),
                                              "state_11": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET")})
        self.assertEqual(docs["report"]["analysis"]["backends"]["native"]["stop_reason"], "total_timeout")
        self.assertEqual(docs["report"]["results"][1]["backends"]["native"]["checked_samples"], 3)

    def test_unknown_reads_only_affect_their_witness(self):
        reads = [{"literal": "fsm.sv:7:9", "sample": 1}, {"memory": "u.mem", "sample": 2}]
        self.native_scenario(property_patch={"cp_10": {"unknown_reads": reads}})
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": ("UNSUPPORTED", "FOUR_STATE_DIFFERENCE"),
                                             "state_11": ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH")})
        record = docs["report"]["results"][0]["backends"]["native"]
        check = json.loads((self.out() / record["check"] / "check.json").read_bytes())
        self.assertEqual(check["unknown_reads"], reads)
        self.assertNotIn("replays", check)

    def test_inconsistent_after_witness(self):
        self.native_scenario(report_patch={"status": "INCONSISTENT", "first_illegal": 3},
                             property_patch={"cp_11": dict(status="INCONCLUSIVE", checked_samples=3,
                                                           reason="inconsistent")})
        docs = self.assert_analyzed(self.analyze(), 2)
        self.assertEqual(self.verdicts(docs)["state_11"][0], "INCONSISTENT")
        self.assertEqual(docs["report"]["results"][0]["backends"]["native"]["witness"], "REPLAYED")

    def test_checked_prefix_against_other_witness(self):
        self.set_formal(backends=["native", "informal"])
        for checked, code, verdict in ((2, 4, "REACHABLE"), (3, 3, "DISAGREEMENT")):
            self.native_scenario(property_patch={"cp_10": dict(status="INCONCLUSIVE", sample=None, trace=None,
                                                               reason="query_timeout", checked_samples=checked)})
            docs = self.assert_analyzed(self.analyze(out=str(checked)), code, str(checked))
            self.assertEqual(self.verdicts(docs)["state_10"][0], verdict)

    def test_reject_inconsistent_progress(self):
        for i, (header, changes) in enumerate((
            ({"budget": {"query_timeout_ms": 1, "total_timeout_s": None}}, {}),
            ({"stop_reason": "total_timeout"}, {}),
            ({"signals": []}, {}), ({"versions": {}}, {}),
            ({}, {"cp_11": {"unknown_reads": [{"memory": "m", "sample": 1}]}}),
            ({}, {"cp_10": {"unknown_reads": []}}),
            ({}, {"cp_10": {"unknown_reads": [{"literal": "f:1:1", "sample": 3}]}}),
            ({}, {"cp_10": {"unknown_reads": [{"memory": "m", "sample": False}]}}),
            ({}, {"cp_10": {"unknown_reads": [{"memory": "m", "held": "m", "sample": 1}]}}),
            ({}, {"cp_10": {"unknown_reads": [{"unexpected": "m", "sample": 1}]}}),
            ({}, {"cp_10": {"checked_samples": 2}}), ({}, {"cp_10": {"reason": "unknown"}}),
            ({}, {"cp_11": {"checked_samples": True}}), ({}, {"cp_11": {"reason": "query_timeout"}}),
            ({}, {"cp_11": {"checked_samples": 3}}), ({}, {"cp_11": {"reason": None}}),
            ({}, {"cp_11": {"status": "INCONCLUSIVE", "checked_samples": 3, "reason": "inconsistent"}}),
            ({}, {"cp_11": {"status": "INCONCLUSIVE", "checked_samples": 3, "reason": "total_timeout"}}),
        )):
            with self.subTest(header=header, changes=changes):
                self.native_scenario(report_patch=header, property_patch=changes)
                docs = self.assert_analyzed(self.analyze(out=str(i)), 3, str(i))
                self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})

    def test_bad_plan(self):
        for value in (False, None, 0, -1, 1.5, 2147483648):
            with self.subTest(value=value):
                self.set_formal(native_budget={"query_timeout_ms": value})
                self.assert_rejected(self.analyze(), 2, "native_budget", out="analyze")
        self.set_formal(backends=["informal"], native_budget={})
        self.assert_rejected(self.analyze(), 2, "native_budget", out="analyze")
