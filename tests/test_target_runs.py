"""The result of the table check must cover every run, not just the first (C07, C12)."""

from test_u3c import NOT_ANCHORED, PLAN, U3cCase
from test_u4a import PLAN as TOGGLE_PLAN, U4aCase


class StatementRuns(U3cCase):
    def test_copy_of_the_same_measurement_does_not_anchor_a_proof(self):
        self.repeat_idle(self.tree.root / "runs/example-u3")
        self.tree.edit(PLAN, lambda doc: doc.update(code_target_runs=[
            {"result": "../../runs/example-u3/idle2-result.json", "coverage": "../../runs/example-u3/idle2.json"}]))
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 4)
        for point in ("seen11_branch", "seen11_line"):
            self.assertEqual(self.verdicts(docs)[point], NOT_ANCHORED)
        self.assertEqual(docs["report"]["analysis"]["targets"]["check"]["distinct_counts"], {"statement": 1})
        self.assertEqual(docs["review"]["candidates"], [])

    def test_second_run_can_fail_the_table(self):
        self.use_fixture("targets-proof-swapped.json")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual(check["status"], "FAILED")
        self.assertTrue(check["failed"])
        self.assertEqual(check["failed"], check["more_runs"][0]["failed"])
        self.assertEqual(check["counts"]["status"], "CONSISTENT")


class ToggleRuns(U4aCase):
    def test_renaming_a_run_cannot_turn_three_toggles_into_candidates(self):
        runs = self.tree.root / "runs/example-u3"
        for suffix in (".json", "-result.json"):
            text = (runs / ("idle-toggle" + suffix)).read_text(encoding="utf-8")
            (runs / ("copy-toggle" + suffix)).write_text(text.replace("idle-toggle", "copy-toggle"), encoding="utf-8")
        self.tree.edit(TOGGLE_PLAN, lambda doc: doc.update(code_target_runs=[
            {"result": "../../runs/example-u3/copy-toggle-result.json",
             "coverage": "../../runs/example-u3/copy-toggle.json"}]))
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 4)
        for point in ("seen10_fall", "seen11_rise", "seen11_fall"):
            self.assertEqual(self.verdicts(docs)[point], NOT_ANCHORED)
            self.assertIn("同じ回数", self.results(docs)[point]["message"])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_second_run_can_fail_all_toggles(self):
        self.edit_target("hi_rise", condition="1'b0")
        docs = self.assert_analyzed(self.run_analyze("--rerun-baseline"), 2)
        check = docs["report"]["analysis"]["targets"]["check"]
        self.assertEqual(check["status"], "FAILED")
        self.assertIn("seen11_fall", check["failed"])
        self.assertEqual(check["more_runs"][0]["counts"]["status"], "MISMATCH")
        self.assertEqual(docs["review"]["candidates"], [])
