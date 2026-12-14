"""Acceptance tests R01 and R02 of docs/acceptance.ja.md (U1d): formal.json for kirimasim-regress.

The checkers and kirimasim are the fakes of tests/fakes. With ``REGRESS``
set to a checkout of kirimasim-regress that has M8 (pull request 2,
d9702782, merged into main as 0ff3547), its own reader judges the
manifest as a runner's regression would.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from typing import Any

import test_u2b
from support import PLAN, AnalyzeCase

TOOLS = ["kirimasim-unr", "kirimasim", "kirimasim-formal", "informal", "kirimasim (replay)"]


class RegressCase(AnalyzeCase):
    def setUp(self) -> None:
        super().setUp()
        self.set_formal(depth=3)
        self.tree.path("out").mkdir()

    def formal(self, name: str = "analyze") -> dict[str, Any]:
        return json.loads((self.out(name) / "formal.json").read_text(encoding="utf-8"))

    def checks(self, name: str = "analyze") -> dict[str, dict[str, Any]]:
        return {c["name"]: c for c in self.formal(name)["checks"]}

    def assert_trace(self, check: dict[str, Any], backend: str, name: str = "analyze") -> None:
        # Relative to out/ (the --regress-out), into the replay of the witness on the unchanged DUT.
        self.assertEqual(check["engine"], backend)
        path = Path(check["trace"])
        self.assertEqual(path.parts[0], name)
        self.assertEqual(path.parts[-4:], (backend, "replay", "replay-3", "wave.vcd"))
        self.assertTrue((self.tree.path("out") / path).is_file())


class R01Statuses(RegressCase):
    def test_fork_alone(self) -> None:
        docs = self.assert_analyzed(self.analyze("--regress-out", "out"), 4)
        formal = self.formal()
        self.assertEqual(formal["schema"], "kirimasim-regress.formal/1")
        self.assertEqual(set(formal), {"schema", "tools", "checks"})
        self.assertEqual([t["name"] for t in formal["tools"]], TOOLS)
        self.assertTrue(all(t["version"].startswith("sha256:") for t in formal["tools"][2:]))
        checks = self.checks()
        state_10 = checks["state_10"]
        self.assertEqual({k: state_10[k] for k in ("kind", "mode", "status", "depth")},
                         {"kind": "cover", "mode": "cover", "status": "reached", "depth": 3})
        self.assert_trace(state_10, "informal")
        self.assertGreaterEqual(state_10["seconds"], 0)
        # The fork does not tell a complete search from its budget (B16): unknown, not unreached.
        self.assertEqual(checks["state_11"], {"name": "state_11", "kind": "cover", "mode": "cover",
                                              "status": "unknown"})
        self.assertIn("formal.json", {o["path"] for o in docs["manifest"]["outputs"]})

    def test_both_checkers(self) -> None:
        self.set_formal(backends=["informal", "native"])
        self.assert_analyzed(self.analyze("--regress-out", "out"), 4)
        checks = self.checks()
        self.assert_trace(checks["state_10"], "informal")
        state_11 = checks["state_11"]
        self.assertEqual({k: state_11[k] for k in ("status", "depth", "engine")},
                         {"status": "unreached", "depth": 3, "engine": "native"})
        self.assertNotIn("trace", state_11)

    def test_native_witness_when_the_fork_has_none(self) -> None:
        self.set_formal(backends=["informal", "native"])
        self.fork_scenario(property_patch={"cp_10": {"status": "INCONCLUSIVE", "sample": None, "vcd": None}})
        self.assert_analyzed(self.analyze("--regress-out", "out"), 4)
        self.assert_trace(self.checks()["state_10"], "native")

    def test_timeout_error_and_already_hit(self) -> None:
        self.set_formal(backends=["informal", "native"], timeout_s=1)
        self.fork_scenario(sleep=30)
        self.native_scenario(sleep=30)
        self.assert_analyzed(self.analyze("--regress-out", "out"), 4)
        self.assertEqual({n: c["status"] for n, c in self.checks().items()},
                         {"state_10": "timeout", "state_11": "timeout"})
        # A witness against a complete bounded miss: an error, whatever the replay said.
        self.set_formal(timeout_s=60)
        self.fork_scenario()
        self.native_scenario(property_patch={"cp_10": {"status": "NOT_REACHED", "sample": None, "trace": None}})
        self.assert_analyzed(self.analyze("--regress-out", "out", out="disagree"), 3, "disagree")
        self.assertEqual(self.checks("disagree")["state_10"]["status"], "error")
        # The simulation hit it: no formal check ran, so the regression learns nothing from it.
        self.tree.use_mode("drive")
        self.assert_analyzed(self.analyze("--regress-out", "out", out="drive"), 4, "drive")
        self.assertEqual(self.checks("drive")["state_10"]["status"], "unknown")

    def test_without_the_option(self) -> None:
        self.assert_analyzed(self.analyze(), 4)
        self.assertFalse((self.out() / "formal.json").exists())


class R01Refused(RegressCase):
    def check(self, *args: str, needle: str) -> None:
        run = self.analyze(*args)
        self.assertEqual(run.code, 2, run.stdout + run.stderr)
        self.assertIn(needle, run.stderr)
        self.assertFalse(self.out().exists())
        self.assertEqual(self.launches(self.fork_log), [])

    def test_no_such_directory(self) -> None:
        self.check("--regress-out", "nowhere", needle="ディレクトリがありません")

    def test_output_outside(self) -> None:
        self.tree.path("elsewhere").mkdir()
        self.check("--regress-out", "elsewhere", needle="下にありません")

    def test_id_too_long_for_a_check_name(self) -> None:
        long = "s" * 101
        self.tree.edit(PLAN, lambda doc: doc["targets"][1].update(id=long))
        self.check("--regress-out", "out", needle=f"対象の ID {long}")


class R02SameAsReport(test_u2b.ProofCase):
    """The checks follow report.json point by point, and say nothing of the proof."""

    backends = ("informal", "native")

    def setUp(self) -> None:
        super().setUp()
        self.set_formal(depth=3)
        self.tree.path("out").mkdir()

    def test_unreachable_is_given_by_the_searches(self) -> None:
        docs = self.assert_proved(self.analyze("--rerun-baseline", "--regress-out", "out"), 0)
        self.assertEqual(self.verdicts(docs)["state_11"], ("UNREACHABLE", "CERTIFICATE_CHECKED"))
        self.assertEqual([c["id"] for c in docs["review"]["candidates"]], ["state_11"])
        text = (self.out() / "formal.json").read_text(encoding="utf-8")
        formal = json.loads(text)
        self.assertEqual([c["name"] for c in formal["checks"]], [r["id"] for r in docs["report"]["results"]])
        self.assertEqual([c["status"] for c in formal["checks"]], ["reached", "unreached"])
        for word in ("UNREACHABLE", "unreachable", "proven", "candidate", "exclude", "certificate", "proof"):
            self.assertNotIn(word, text)


@unittest.skipUnless(os.environ.get("REGRESS"), "REGRESS（M8 のある kirimasim-regress）を指定したときだけ")
class R01RegressReader(AnalyzeCase):
    """The manifest as kirimasim-regress's own reader judges it in a runner's attempt."""

    backends = ("informal", "native")

    def setUp(self) -> None:
        super().setUp()
        self.set_formal(depth=3)
        sys.path.insert(0, str(Path(os.environ["REGRESS"]) / "src"))
        self.addCleanup(sys.path.remove, str(Path(os.environ["REGRESS"]) / "src"))
        from kirimasim_regress.plan import formal_rules
        from kirimasim_regress.run import formal
        self.rules, self.reader = formal_rules, formal
        self.regression = self.base / "regression"
        self.attempt = self.regression / "runs" / "t" / "unseeded" / "attempt-1"
        (self.attempt / "out").mkdir(parents=True)

    def collect(self, *rules: dict[str, Any]) -> dict[str, Any]:
        return self.reader.collect(self.attempt, self.regression,
                                   self.rules.source({"manifest": "unr/formal.json", "rules": list(rules)}))

    def test_rules(self) -> None:
        out = self.attempt / "out" / "unr"
        run = self.run_unr("analyze", PLAN, "--out", str(out), "--regress-out", str(self.attempt / "out"))
        self.assertEqual(run.code, 4, run.stdout + run.stderr)
        evidence = self.collect({"check": "state_10", "expect": ["reached"]},
                                {"check": "state_11", "expect": ["unreached"], "min_depth": 3})
        self.assertEqual(evidence["error"], "")
        self.assertEqual({o["name"]: o["verdict"] for o in evidence["observations"]},
                         {"state_10": "pass", "state_11": "pass"})
        self.assertIsNone(self.reader.verdict(evidence))
        deeper = self.collect({"check": "state_11", "expect": ["unreached"], "min_depth": 4})
        self.assertEqual(self.reader.verdict(deeper)[0], "fail")
        # The regression refuses a bounded miss without min_depth before any run.
        with self.assertRaises(ValueError):
            self.rules.source({"manifest": "unr/formal.json", "rules": [{"check": "state_11", "expect": ["unreached"]}]})


if __name__ == "__main__":
    unittest.main()
