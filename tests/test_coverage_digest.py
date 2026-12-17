"""kirimasim #280 binds result.json to the exact bytes of its coverage output."""

from support import AnalyzeCase, ScanCase, sha256_file
from test_u3c import U3cCase

COV = "runs/example/idle.json"
RESULT = "runs/example/idle-result.json"


class Digest(ScanCase):
    def set_digest(self, value):
        self.tree.edit(RESULT, lambda doc: doc["files"].update(coverage_sha256=value))

    def test_optional_only_when_absent(self):
        self.assertEqual(self.scan().code, 0)
        self.assertFalse(self.assert_complete(0)["report"]["simulation"]["coverage_sha256_verified"])
        actual = sha256_file(self.tree.path(COV))
        self.set_digest([actual])
        self.assertEqual(self.scan(out="match").code, 0)
        self.assertTrue(self.assert_complete(0, "match")["report"]["simulation"]["coverage_sha256_verified"])
        for i, bad in enumerate((None, actual, [], [actual, actual], [0], ["a" * 63], [actual.upper()], ["0" * 64])):
            with self.subTest(bad=bad):
                self.set_digest(bad)
                self.assert_rejected(self.scan(out=str(i)), 2, "files.coverage_sha256", out=str(i))

    def test_out_of_date_even_when_json_values_match(self):
        path = self.tree.path(COV)
        self.set_digest([sha256_file(path)])
        path.write_bytes(path.read_bytes() + b"\n")
        self.assert_rejected(self.scan(), 2, "files.coverage_sha256", "一致しません")

    def test_drive_over_idle_at_same_path_and_design(self):
        self.set_digest([sha256_file(self.tree.path(COV))])
        self.tree.path(COV).write_bytes(self.tree.path("runs/example/drive.json").read_bytes())
        self.assert_rejected(self.scan(), 2, "files.coverage_sha256", "一致しません")


class Rerun(AnalyzeCase):
    def test_process_failed_after_writing_result(self):
        self.sim_scenario(baseline_process_exit=1)
        self.assert_rejected(self.analyze("--rerun-baseline"), 2, "基準再実行", out="analyze")
        self.assertEqual(self.launches(self.fork_log), [])

    def test_baseline(self):
        self.sim_scenario(wrong_digest=True)
        self.assert_rejected(self.analyze("--rerun-baseline"), 2, "基準再実行", "coverage_sha256", out="analyze")
        self.assertEqual(self.launches(self.fork_log), [])

    def test_replay(self):
        self.sim_scenario(wrong_digest=True)
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(self.verdicts(docs)["state_10"], ("ERROR", "REPLAY_FAILED"))
        self.assertIn("coverage_sha256", docs["report"]["results"][0]["message"])


class TableRuns(U3cCase):
    def test_invalid_monitor_run_with_matching_coverage(self):
        for n, scenario in enumerate((dict(baseline_process_exit=1),
                                      dict(baseline_reports={"error": 1, "assertion_failures": 1}))):
            with self.subTest(scenario=scenario):
                self.sim_scenario(**scenario)
                name = f"invalid-monitor-{n}"
                docs = self.assert_analyzed(self.run_analyze(out=name), 2, name)
                self.assertEqual({r["verdict"] for r in docs["report"]["results"]}, {"MAPPING_ERROR"})
                self.assertEqual(docs["review"]["candidates"], [])
        self.assertEqual(self.launches(self.fork_log), [])

    def test_extra_run_before_monitoring(self):
        self.tree.edit("runs/example-u3/drive-result.json",
                       lambda doc: doc["files"].update(coverage_sha256=["0" * 64]))
        self.assert_rejected(self.run_analyze(), 2, "drive-result", "coverage_sha256", out="analyze")
        self.assertEqual(self.launches(self.sim_log), [])

    def test_monitor_run(self):
        self.sim_scenario(wrong_digest=True)
        docs = self.assert_analyzed(self.run_analyze(), 2)
        for row in docs["report"]["results"]:
            self.assertEqual(row["verdict"], "MAPPING_ERROR")
            self.assertIn("coverage_sha256", row["message"])
        self.assertEqual(self.launches(self.fork_log), [])
