"""C05 / G2. A location alone can never authorize an exclusion."""

import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from kirimasim_unr.jsonutil import sha256_hex
from kirimasim_unr.review import audit, code_reference
from support import REPO, ScanCase, sha256_file

REGRESS = Path(os.environ.get("REGRESS", "")) / "src"
PLAN = "docs/example-u5/plan-review.json"
SIM = os.environ.get("KIRIMASIM", "")
GEN = os.environ.get("UNR_TARGETS", "")
TOOLS = all(os.access(os.environ.get(k, ""), os.X_OK) for k in
            ("KIRIMASIM", "FORK", "NATIVE_VECTORS", "PROOF_TOOLS", "UNR_TARGETS"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def fixture_entry(root, candidate):
    """Test data only, never a real human approval."""
    manifest = root / "reviewed/manifest.json"
    return dict(build="demo", kind=candidate["regress"]["kind"], point=candidate["regress"]["point"],
                reason="C05 fixture", approved_by="test-fixture",
                evidence=f"reviewed/manifest.json#sha256={sha256_file(manifest)}&point_key={candidate['point_key']}")


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.current = self.root / "current"
        self.reviewed = self.root / "reviewed"
        self.current.mkdir()
        self.reviewed.mkdir()
        self.code = self.root / "code.json"
        self.entry = self.root / "row.json"
        self.point = dict(id="a", kind="branch", name="tb.dut", source_name="rtl/例.sv",
                          source={"coverage": [0, 8, 5]}, ordinal=0, arm="true", scan="MISS", counters={"count": 0},
                          point_key="1"*64, model_key="2"*64, run_key="3"*64)
        self.sim = dict(design="4"*64, tool=dict(name="kirimasim", version="0.7.5", commit="abcd"))
        self.old = self.bundle(self.reviewed, self.point)
        self.bundle(self.current, self.point)
        self.approval = fixture_entry(self.root, self.old)
        write(self.entry, self.approval)
        point = dict(id=self.approval["point"], kind="branch", hierarchy="tb.dut", source="rtl/例.sv",
                     line=8, column=5, counted=True, label="true")
        self.measurement = dict(build="demo", simulator="kirimasim", version="kirimasim 0.7.5 (commit abcd)",
                                fingerprint=self.sim["design"], error=None, counts=[0], point_set=0, evidence=[1])
        self.case = dict(configuration="demo", path="attempt/coverage.json", sha256="5"*64, kind="functional",
                         result="pass", eligible=True, fingerprint=self.sim["design"], point_set=0, counts=[0])
        self.observation = dict(configuration="demo", diagnostic=False, incomplete=False, result="pass",
                                simulator="kirimasim", version=self.measurement["version"], cases=[self.case])
        self.regression = dict(schema="kirimasim-regress.code-coverage/2", measurements=[self.measurement],
                               point_sets=[[point]], kind="code", partial=False, interrupted=False,
                               unselected_builds=[], observations=[self.observation])
        write(self.code, self.regression)

    def bundle(self, root, point):
        data = b"fixture"
        (root / "check.txt").write_bytes(data)
        candidate = dict(id="a", review="PENDING", structure={"anchored": True}, verdict="UNREACHABLE",
                         regress=code_reference(point), evidence=[dict(path="check.txt", sha256=sha256_hex(data))],
                         **{k: point[k] for k in ("point_key", "model_key", "run_key")})
        write(root / "review-candidates.json", dict(schema="kirimasim-unr.review/1", candidates=[candidate]))
        write(root / "points.json", dict(schema="kirimasim-unr.points/1", points=[point]))
        result = dict(id="a", verdict="UNREACHABLE", candidate=True, proof={"check": "VALID"})
        write(root / "report.json", dict(schema="kirimasim-unr.report/1", results=[result], simulation=self.sim))
        outputs = [dict(path=p.name, sha256=sha256_file(p)) for p in root.iterdir() if p.name != "manifest.json"]
        write(root / "manifest.json", dict(schema="kirimasim-unr.manifest/1", command="analyze", complete=True,
                                           exit_code=0, outputs=outputs, tool={"name": "kirimasim-unr"}))
        return candidate

    def status(self):
        return audit(self.current, self.code, self.entry, "demo")["status"]

    def test_regression_ids_distinguish_location_direction_and_kind(self):
        ref = code_reference(self.point)
        for change in ({"arm": "false"}, {"ordinal": 1}, {"source": {"coverage": [0, 8, 31]}},
                       {"source_name": "rtl/other.sv"}, {"kind": "line"}, {"name": "tb.dut2"}):
            self.assertNotEqual(ref["point"], code_reference(dict(self.point, **change))["point"])
        self.assertEqual(ref, code_reference(dict(self.point, source={"coverage": [3, 8, 5]})))
        self.assertIsNone(code_reference(dict(self.point, source_name="")))
        for kind, arm, expected, counted in (
                ("expression", "true@1", "expr", True), ("expression", "false-masked@1", "expr", False),
                ("fsm", "state@3", "fsm_state", True), ("fsm", "arc@2-1", "fsm_arc", True),
                ("fsm", "arc@other", "fsm_arc", False)):
            row = code_reference(dict(self.point, kind=kind, arm=arm))
            self.assertEqual((row["kind"], row["counted"]), (expected, counted))

    def test_pinned_review_and_missing_or_changed_evidence(self):
        self.assertEqual(self.status(), "MATCHED")
        for root in (self.current, self.reviewed):
            check = root / "check.txt"
            check.write_bytes(b"different")
            self.assertEqual(self.status(), "RECHECK")
            check.unlink()
            self.assertEqual(self.status(), "RECHECK")
            check.write_bytes(b"fixture")
        with (self.reviewed / "manifest.json").open("ab") as handle:
            handle.write(b" ")
        self.assertEqual(self.status(), "RECHECK")

    def test_changes_to_proof_scope_revoke_the_match(self):
        for key in ("model_key", "run_key", "point_key"):
            self.bundle(self.current, dict(self.point, **{key: "5"*64}))
            self.assertEqual(self.status(), "RECHECK")

    def test_missing_human_fields_and_retargeting(self):
        for fields in ({"approved_by": " "}, {"reason": ""}, {"point": "6"*64}, {"kind": "toggle"},
                       {"evidence": self.approval["evidence"][:-1] + "2"}, {"build": "other"},
                       {"evidence": "../" + self.approval["evidence"]}):
            write(self.entry, dict(self.approval, **fields))
            self.assertEqual(self.status(), "RECHECK")

    def test_nonzero_hit_or_incompatible_measurement(self):
        for change in ({"counts": [1]}, {"counts": [False]}, {"counts": []}, {"point_set": -1},
                       {"error": "incomplete"}, {"version": "old"}, {"fingerprint": "6"*64}):
            write(self.code, dict(self.regression, measurements=[dict(self.measurement, **change)]))
            self.assertEqual(self.status(), "RECHECK")
        self.regression["point_sets"][0][0]["column"] = 31
        write(self.code, self.regression)
        self.assertEqual(self.status(), "RECHECK")

    def test_partial_or_inconsistent_aggregate(self):
        for change in ({"partial": True}, {"interrupted": True}, {"observations": []},
                       {"observations": [dict(self.observation, incomplete=True)]},
                       {"observations": [self.observation, self.observation]}):
            write(self.code, dict(self.regression, **change))
            self.assertEqual(self.status(), "RECHECK")
        for change in ({"counts": [1]}, {"counts": [False]}, {"point_set": False}, {"eligible": False},
                       {"fingerprint": "6"*64}, {"result": "fail"}, {"configuration": "other"}):
            observed = dict(self.observation, cases=[dict(self.case, **change)])
            write(self.code, dict(self.regression, observations=[observed]))
            self.assertEqual(self.status(), "RECHECK")


@unittest.skipUnless(TOOLS and (REGRESS / "kirimasim_regress/run/kirimasim_coverage.py").is_file(),
                     "未実施: 本体、生成器、両検証器、証明書検査器、REGRESS の M3c が必要です")
class RealReview(ScanCase):
    fixtures = False

    def test_c05_review_and_expiry(self):
        sys.path.insert(0, str(REGRESS))
        self.addCleanup(sys.path.remove, str(REGRESS))
        from kirimasim_regress.run import code_coverage as regress
        from kirimasim_regress.plan.rtl_goals import exclusion

        root = self.tree.root
        shutil.copytree(REPO / "docs/example-u5", root / "docs/example-u5")
        runs = root / "runs/example-u5"
        runs.mkdir()
        for mode in ("drive", "idle"):
            subprocess.run([SIM, "--top=tb", "--state=4", "--code-coverage=line,branch",
                            f"--coverage=runs/example-u5/{mode}.json", f"--result=runs/example-u5/{mode}-result.json",
                            "docs/example-u5/branch.sv", "docs/example-u5/tb_branch.sv", "+" + mode],
                           cwd=root, check=True, timeout=30, capture_output=True)
        data = self.tree.read("runs/example-u5/drive.json")
        if "sources" not in data:
            self.skipTest("未実施: 本体のファイル名が必要です")
        (runs / "targets.json").write_bytes(subprocess.check_output(
            [GEN, "branch_demo", "clk", "docs/example-u5/branch.sv"], cwd=root, timeout=30))
        for name in ("reviewed", "current"):
            run = self.run_unr("analyze", PLAN, "--out", "out/" + name, "--rerun-baseline",
                               "--native", os.environ["NATIVE_VECTORS"])
            self.assertEqual(run.code, 0, run.stderr + run.stdout)
        docs = self.documents("reviewed")
        candidates = docs["review"]["candidates"]
        self.assertEqual([c["id"] for c in candidates], ["branch_5", "branch_31"])
        entry = exclusion(fixture_entry(root / "out", candidates[0]))
        write(self.out("row.json"), entry)
        # Exercise the regression collector on the simulator's own result and coverage
        # files. Supply the attempt metadata without starting a second simulator.
        shutil.copyfile(runs / "drive-result.json", runs / "result.json")
        build = dict(name="demo", simulator="kirimasim")
        attempt = SimpleNamespace(item="branches", test="drive", seed=0, attempt=1, wave=False,
                                  klass="pass", start=0, directory=runs, spec=dict(build="demo"),
                                  build=build, order=0, kind="test")
        code = root / regress.FILE
        code.parent.mkdir()

        # Newer collectors recheck a bound exclusion through the CLI. Use
        # this checkout's real audit command, independent of installed tools.
        live_review = "review_root" in inspect.signature(regress.collect).parameters
        if live_review:
            command = root / "kirimasim-unr"
            command.write_text(f"""#!{sys.executable}
import sys
sys.path.insert(0, {str(REPO)!r})
from kirimasim_unr.cli import main
sys.exit(main())
""", encoding="utf-8")
            command.chmod(0o755)

        def score(entries, *, review=True):
            goal = dict(build="demo", scope="tb.dut", branch=100)
            model = dict(plan={}, defaults={}, item=[], build=[build], coverage=dict(code=[goal], exclude=entries))
            options = {"review_root": root / "out"} if live_review and review else {}
            with patch.dict(os.environ, PATH=str(root) + os.pathsep + os.environ["PATH"]):
                report = regress.collect(model, [attempt], root.resolve(), False, False, None, **options)
            self.assertIsNone(report["measurements"][0]["error"])
            write(code, report)
            saved = regress.read_saved(root, regress.digest(model), required=True)
            self.assertEqual(list(regress.summary_lines(saved)), list(regress.summary_lines(report)))
            available = {r["id"] for r in saved["point_sets"][0] if r["counted"]}
            self.assertTrue(all(c["regress"]["point"] in available for c in candidates))
            return tuple(saved["goals"][0][k] for k in ("raw_counted", "raw_total", "counted", "total"))

        def check():
            run = self.run_unr("audit", "out/current", "--code", regress.FILE,
                               "--exclusion", "out/row.json", "--build", "demo")
            result = json.loads(run.stdout)
            self.assertEqual(run.code, 0 if result["status"] == "MATCHED" else 4)
            return result["status"]

        self.assertEqual(score([]), (8, 10, 8, 10))
        self.assertEqual(check(), "MATCHED")
        if live_review:
            self.assertEqual(score([entry], review=False), (8, 10, 8, 10))
        self.assertEqual(score([entry]), (8, 10, 8, 9))
        self.assertEqual(check(), "MATCHED")
        write(self.out("row.json"), dict(entry, point=candidates[1]["regress"]["point"]))
        self.assertEqual(check(), "RECHECK")
        write(self.out("row.json"), entry)
        (self.out("reviewed") / candidates[0]["evidence"][0]["path"]).write_bytes(b"changed")
        self.assertEqual(check(), "RECHECK")
        if live_review:
            self.assertEqual(score([entry]), (8, 10, 8, 10))
        self.assertEqual(score([]), (8, 10, 8, 10))
