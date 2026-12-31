"""U3: scan reads the line and branch points of kirimasim's code coverage (spec IN-01 to IN-04).

The inputs are the example run again with ``--code-coverage=line,branch``
(tests/fixtures/u3). analyze has no formal target for a code point yet
(spec section 7, decision D6), so an unhit one stays UNSUPPORTED.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from typing import Any

from support import PLAN as COVER_PLAN
from support import REPO, AnalyzeCase, ScanCase, sha256_file

from kirimasim_unr.keys import point_key

PLAN = "docs/example/plan-code.json"
IDLE = "runs/example/idle-code.json"
IDLE_RESULT = "runs/example/idle-code-result.json"
FIXTURES = REPO / "tests" / "fixtures" / "u3"
KIRIMASIM = os.environ.get("KIRIMASIM", "")


def code_target(target_id: str, kind: str, source: list[int], ordinal: int, arm: str,
                name: str = "tb.dut") -> dict[str, Any]:
    return {"id": target_id, "kind": kind, "name": name, "source": source, "ordinal": ordinal, "arm": arm}


class CodeCase(ScanCase):
    def setUp(self) -> None:
        super().setUp()
        shutil.copyfile(REPO / PLAN, self.tree.path(PLAN))
        for path in sorted(FIXTURES.glob("*.json")):
            shutil.copyfile(path, self.tree.runs / path.name)

    def rows(self, name: str = "scan") -> dict[str, dict[str, Any]]:
        return {p["id"]: p for p in self.documents(name)["points"]["points"]}

    def classes(self, name: str = "scan") -> dict[str, tuple[str, str | None]]:
        return {i: (p["scan"], p["reason"]) for i, p in self.rows(name).items()}

    def add_target(self, target: dict[str, Any]) -> None:
        self.tree.edit(PLAN, lambda doc: doc["targets"].append(target))

    def use_drive(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc["simulation"].update(
            result="../../runs/example/drive-code-result.json", coverage="../../runs/example/drive-code.json"))


class Scan(CodeCase):
    def test_idle(self) -> None:
        run = self.scan(plan=PLAN)
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0, plan=PLAN)
        self.assertEqual(self.classes(), {
            "state_10": ("MISS", None), "state_11": ("MISS", None),
            "if_en_true": ("MISS", None), "if_en_false": ("HIT", None),
            "hi_update": ("MISS", None), "lo_update": ("MISS", None),
        })
        rows = self.rows()
        self.assertEqual(rows["if_en_false"]["counters"], {"count": 4})
        self.assertEqual((rows["if_en_true"]["ordinal"], rows["if_en_true"]["arm"]), (0, "true"))
        self.assertIsNone(rows["if_en_true"]["label"])
        self.assertNotIn("ordinal", rows["state_10"])
        report = docs["report"]
        # 16 measured points (14 lines, 2 branches), 4 selected; 3 unmeasured rows (a loop, 2 initializers).
        self.assertEqual(report["unselected_by_kind"]["code"], {"line": 12, "branch": 0, "toggle": 0})
        self.assertEqual(report["unselected_by_kind"]["code_unmeasured"], {"line": 2, "branch": 1, "toggle": 0})
        self.assertEqual(report["simulation"]["options"], ["--state=4", "--code-coverage=line,branch"])

    def test_drive(self) -> None:
        self.use_drive()
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        classes = self.classes()
        self.assertEqual(classes["if_en_true"], ("HIT", None))
        self.assertEqual(classes["if_en_false"], ("MISS", None))
        self.assertEqual((classes["hi_update"], classes["state_10"]), (("HIT", None), ("HIT", None)))

    def test_unmeasured_point(self) -> None:
        # The declaration initializer of hi is a line kirimasim does not measure: not a miss.
        self.add_target(code_target("hi_init", "line", [0, 2, 9], 0, ""))
        self.assertEqual(self.scan(plan=PLAN).code, 4)
        row = self.rows()["hi_init"]
        self.assertEqual((row["scan"], row["reason"]), ("UNSUPPORTED", "UNMEASURED"))
        self.assertIn("initializer", row["message"])
        self.assertEqual(self.documents()["report"]["unselected_by_kind"]["code_unmeasured"]["line"], 1)

    def test_coverage_scope(self) -> None:
        # The run measured tb.dut only: the rows of tb (the testbench's loop) are not in the file.
        def scoped(doc: dict) -> None:
            doc["code"]["scopes"] = ["tb.dut"]
            for part in ("points", "unmeasured"):
                doc["code"][part] = [r for r in doc["code"][part] if r["instance"] == "tb.dut"]
        self.tree.edit(IDLE, scoped)
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].insert(3, "--coverage-scope=tb.dut"))
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        report = self.documents()["report"]
        self.assertEqual(report["simulation"]["options"],
                         ["--state=4", "--code-coverage=line,branch", "--coverage-scope=tb.dut"])
        self.assertEqual(report["unselected_by_kind"]["code_unmeasured"], {"line": 2, "branch": 0, "toggle": 0})

    def with_toggle(self, rise: int = 0, fall_arm: str = "fall@0", unmeasured_arm: str = "") -> None:
        """A code-2 run (kirimasim main 93613a0b and later), with the toggle rows of hi."""
        def change(doc: dict) -> None:
            doc["code"].update(definitions="code-2", kinds=["line", "branch", "toggle"])
            doc["code"]["points"] += [
                {"kind": "toggle", "instance": "tb.dut", "source": [0, 2, 9], "ordinal": 0, "arm": "rise@0",
                 "count": rise},
                {"kind": "toggle", "instance": "tb.dut", "source": [0, 2, 9], "ordinal": 1, "arm": fall_arm,
                 "count": 0},
            ]
            doc["code"]["unmeasured"].append({"kind": "toggle", "instance": "tb.dut", "source": [0, 4, 9],
                                              "ordinal": 0, "arm": unmeasured_arm, "reason": "non-integral"})
        self.tree.edit(IDLE, change)
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].__setitem__(2, "--code-coverage=line,branch,toggle"))

    def test_toggle(self) -> None:
        # The U4 entry: a toggle point is one direction of one bit, classified by kirimasim's count.
        self.with_toggle()
        self.add_target(code_target("hi_rise", "toggle", [0, 2, 9], 0, "rise@0"))
        self.add_target(code_target("r_rise", "toggle", [0, 4, 9], 0, ""))
        self.assertEqual(self.scan(plan=PLAN).code, 4)
        self.assertEqual(self.classes()["hi_rise"], ("MISS", None))
        self.assertEqual(self.classes()["r_rise"], ("UNSUPPORTED", "UNMEASURED"))
        self.assertEqual(self.documents()["report"]["unselected_by_kind"]["code"]["toggle"], 1)
        self.tree.edit(IDLE, lambda d: d["code"]["points"][-2].update(count=3))
        self.assertEqual(self.scan(out="hit", plan=PLAN).code, 4)
        self.assertEqual(self.classes("hit")["hi_rise"], ("HIT", None))

    def test_toggle_arms(self) -> None:
        # The plan and the coverage both spell a direction and a bit offset: rise@0, fall@12.
        original = self.tree.path(IDLE).read_text(encoding="utf-8")
        self.with_toggle()
        for name, arm in (("no bit", "rise"), ("leading zero", "rise@01"), ("other word", "up@0")):
            with self.subTest(name):
                self.tree.edit(PLAN, lambda d: d.update(targets=[d["targets"][0]]))
                self.add_target(code_target("bad", "toggle", [0, 2, 9], 0, arm))
                run = self.scan(out=name.replace(" ", "-"), plan=PLAN)
                self.assertEqual(run.code, 2)
                self.assertIn("rise@<ビット>", run.stderr)
        for name, change in (("measured", {"fall_arm": "fall"}), ("unmeasured", {"unmeasured_arm": "rise@0"})):
            with self.subTest(name):
                self.tree.edit(PLAN, lambda d: d.update(targets=[d["targets"][0]]))
                self.tree.path(IDLE).write_text(original, encoding="utf-8")
                self.with_toggle(**change)
                run = self.scan(out=f"coverage-{name}", plan=PLAN)
                self.assertEqual(run.code, 2)
                self.assertIn("toggle の arm", run.stderr)

    def test_nested_and_repeated_scopes(self) -> None:
        # kirimasim keeps the outermost scope: tb.dut inside tb, or tb given twice, records ["tb"].
        original = self.tree.path(IDLE_RESULT).read_text(encoding="utf-8")
        for name, scopes in (("nested", ["tb.dut", "tb"]), ("repeated", ["tb", "tb"])):
            with self.subTest(name):
                self.tree.path(IDLE_RESULT).write_text(original, encoding="utf-8")

                def with_scopes(d: dict) -> None:
                    d["args"][3:3] = [f"--coverage-scope={s}" for s in scopes]
                self.tree.edit(IDLE_RESULT, with_scopes)
                self.assertEqual(self.scan(out=name, plan=PLAN).code, 0)

    def test_keys(self) -> None:
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        rows = self.rows()
        design = self.documents()["report"]["simulation"]["design"]
        # A cover's key is built as before; a code point adds its ordinal and arm.
        self.assertEqual(rows["state_10"]["point_key"], point_key(design, "cover-property", "tb.dut.cp_10",
                                                                  (0, 12, 3)))
        self.assertEqual(rows["if_en_true"]["point_key"], point_key(design, "branch", "tb.dut", (0, 6, 5), 0, "true"))
        keys = {rows[i][k] for i in ("if_en_true", "if_en_false") for k in ("point_key",)}
        self.assertEqual(len(keys), 2)
        self.assertNotEqual(rows["if_en_true"]["model_key"], rows["if_en_false"]["model_key"])


class Mapping(CodeCase):
    CASES = [
        ("other ordinal", code_target("x", "branch", [0, 6, 5], 2, "true"), "NOT_FOUND"),
        ("other column", code_target("x", "line", [0, 7, 8], 0, ""), "NOT_FOUND"),
        ("other instance", code_target("x", "line", [0, 7, 7], 0, "", name="tb.dut.sub"), "NOT_FOUND"),
        ("kind not measured", code_target("x", "toggle", [0, 2, 9], 0, "rise@0"), "NOT_FOUND"),
    ]

    def test_mapping_errors(self) -> None:
        original = self.tree.path(PLAN).read_text(encoding="utf-8")
        for name, target, reason in self.CASES:
            with self.subTest(name):
                self.tree.path(PLAN).write_text(original, encoding="utf-8")
                self.add_target(target)
                shutil.rmtree(self.out(), ignore_errors=True)
                self.assertEqual(self.scan(plan=PLAN).code, 2)
                self.assertEqual(self.classes()["x"], ("MAPPING_ERROR", reason))

    def test_rows_told_apart_only_by_file_number(self) -> None:
        # An included file can put a statement at the same line and column of the same instance.
        def twin(doc: dict) -> None:
            row = next(r for r in doc["code"]["points"] if r["kind"] == "line" and r["source"] == [0, 7, 7])
            doc["code"]["points"].append(dict(row, source=[1, 7, 7], count=9))
        self.tree.edit(IDLE, twin)
        self.assertEqual(self.scan(plan=PLAN).code, 2)
        self.assertEqual(self.classes()["hi_update"], ("MAPPING_ERROR", "DUPLICATE_NAME"))

    def test_other_arm(self) -> None:
        # The ordinal is the identity; a different arm at the same ordinal is a mapping error.
        self.tree.edit(PLAN, lambda doc: doc["targets"][2].update(arm="false"))
        self.assertEqual(self.scan(plan=PLAN).code, 2)
        self.assertEqual(self.classes()["if_en_true"], ("MAPPING_ERROR", "ARM_MISMATCH"))

    def test_file_number_changed(self) -> None:
        self.tree.edit(PLAN, lambda doc: doc["targets"][2]["source"].__setitem__(0, 1))
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        row = self.rows()["if_en_true"]
        self.assertEqual(row["scan"], "MISS")
        self.assertEqual(row["warnings"], [{"code": "SOURCE_FILE_NUMBER_CHANGED", "plan": 1, "coverage": 0}])

    def test_no_code_part(self) -> None:
        # The plan selects a line, but the run had no --code-coverage.
        self.tree.edit(PLAN, lambda doc: doc["simulation"].update(
            result="../../runs/example/idle-result.json", coverage="../../runs/example/idle.json"))
        self.assertEqual(self.scan(plan=PLAN).code, 2)
        self.assertEqual(self.classes()["hi_update"], ("MAPPING_ERROR", "NOT_FOUND"))


class Rejected(CodeCase):
    PLAN_CASES = [
        ("line with an arm", lambda d: d["targets"][4].update(arm="true"), "line の arm"),
        ("outside the instance", lambda d: d["targets"][4].update(name="tb"), "simulation.instance"),
        ("no ordinal", lambda d: d["targets"][4].pop("ordinal"), "ordinal"),
        ("a label", lambda d: d["targets"][4].update(label="x"), "label"),
        ("twice", lambda d: d["targets"].append(dict(d["targets"][4], id="again")), "二重に選択"),
        ("twice by file number", lambda d: d["targets"].append(dict(d["targets"][4], id="again", source=[9, 7, 7])),
         "二重に選択"),
    ]
    COVERAGE_CASES = [
        ("code-2 without toggle", lambda d: d["code"].update(definitions="code-2"), "code.definitions"),
        ("kinds of another run", lambda d: d["code"].update(kinds=["line"]), "選択されていない種類"),
        ("a row twice", lambda d: d["code"]["points"].append(d["code"]["points"][0]), "重複"),
        ("negative count", lambda d: d["code"]["points"][0].update(count=-1), "code.points[0].count"),
        ("measured without instance", lambda d: d["code"]["points"][0].update(instance=""), "no-instance"),
        ("count and reason", lambda d: d["code"]["points"][0].update(reason="loop"), "reason"),
    ]

    def test_plans(self) -> None:
        original = self.tree.path(PLAN).read_text(encoding="utf-8")
        for name, change, needle in self.PLAN_CASES:
            with self.subTest(name):
                self.tree.path(PLAN).write_text(original, encoding="utf-8")
                self.tree.edit(PLAN, change)
                self.assert_rejected(self.scan(plan=PLAN), 2, needle)

    def test_coverage_files(self) -> None:
        original = self.tree.path(IDLE).read_text(encoding="utf-8")
        for name, change, needle in self.COVERAGE_CASES:
            with self.subTest(name):
                self.tree.path(IDLE).write_text(original, encoding="utf-8")
                self.tree.edit(IDLE, change)
                self.assert_rejected(self.scan(plan=PLAN), 2, needle)

    def test_scopes(self) -> None:
        result = self.tree.path(IDLE_RESULT).read_text(encoding="utf-8")
        coverage = self.tree.path(IDLE).read_text(encoding="utf-8")

        cases = [
            ("other scope", lambda d: d["args"].insert(3, "--coverage-scope=tb.dut"), None, "code.scopes"),
            ("row outside", None, lambda d: d["code"].update(scopes=["tb.dut"]), "code.scopes の外"),
        ]
        for name, change_result, change_coverage, needle in cases:
            with self.subTest(name):
                self.tree.path(IDLE_RESULT).write_text(result, encoding="utf-8")
                self.tree.path(IDLE).write_text(coverage, encoding="utf-8")
                if change_result:
                    self.tree.edit(IDLE_RESULT, change_result)
                if change_coverage:
                    self.tree.edit(IDLE, change_coverage)
                self.assert_rejected(self.scan(plan=PLAN), 2, needle)

    def test_code_part_without_the_option(self) -> None:
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].remove("--code-coverage=line,branch"))
        self.assert_rejected(self.scan(plan=PLAN), 2, "--code-coverage のない実行")

    def test_option_without_the_code_part(self) -> None:
        self.tree.edit(IDLE, lambda d: d.pop("code"))
        self.assert_rejected(self.scan(plan=PLAN), 2, "code がありません")


class Analyze(CodeCase):
    def test_code_points_have_no_formal_target(self) -> None:
        # Only code targets: nothing for the verifiers, so none of their executables is needed.
        self.tree.edit(PLAN, lambda doc: doc.update(targets=doc["targets"][2:]))
        run = self.run_unr("analyze", PLAN, "--out", "out/analyze")
        self.assertEqual(run.code, 4, run.stderr)
        report = self.documents("analyze")["report"]
        verdicts = {r["id"]: (r["verdict"], r["reason"]) for r in report["results"]}
        self.assertEqual(verdicts, {
            "if_en_true": ("UNSUPPORTED", "NO_FORMAL_TARGET"), "if_en_false": ("NOT_RUN", "ALREADY_HIT"),
            "hi_update": ("UNSUPPORTED", "NO_FORMAL_TARGET"), "lo_update": ("UNSUPPORTED", "NO_FORMAL_TARGET"),
        })
        self.assertEqual(report["analysis"]["backends"], {})


class MixedAnalyze(AnalyzeCase):
    """Covers and code points in one plan, with the fake verifiers: the covers go on as in U1."""

    backends = ("informal", "native")

    def setUp(self) -> None:
        super().setUp()
        for path in sorted(FIXTURES.glob("*.json")):
            shutil.copyfile(path, self.tree.runs / path.name)
        plan = (REPO / PLAN).read_text(encoding="utf-8")
        self.tree.path(COVER_PLAN).write_text(plan, encoding="utf-8")
        self.set_formal(backends=list(self.backends))

    def test_covers_are_searched_and_code_points_are_not(self) -> None:
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {
            "state_10": ("REACHABLE", "WITNESS_REPLAYED"),
            "state_11": ("INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH"),
            "if_en_true": ("UNSUPPORTED", "NO_FORMAL_TARGET"), "if_en_false": ("NOT_RUN", "ALREADY_HIT"),
            "hi_update": ("UNSUPPORTED", "NO_FORMAL_TARGET"), "lo_update": ("UNSUPPORTED", "NO_FORMAL_TARGET"),
        })
        # One search per verifier, for the covers only.
        self.assertEqual(len(self.launches(self.fork_log)), 1)
        self.assertEqual(len(self.launches(self.native_log)), 1)


@unittest.skipUnless(KIRIMASIM and os.access(KIRIMASIM, os.X_OK),
                     "未実施: 環境変数 KIRIMASIM に --code-coverage のある kirimasim（CLI 2.10 以降）を指定すると、"
                     "例題をコードカバレッジ付きで実行して固定入力と照合します")
class RealKirimasim(CodeCase):
    def setUp(self) -> None:
        super().setUp()
        for mode in ("idle", "drive"):
            for name in (f"{mode}-code.json", f"{mode}-code-result.json"):
                self.tree.path(f"runs/example/{name}").unlink()
            process = subprocess.run(
                [KIRIMASIM, "--state=4", "--top=tb", "--code-coverage=line,branch",
                 f"--coverage=runs/example/{mode}-code.json", f"--result=runs/example/{mode}-code-result.json",
                 "docs/example/fsm.sv", "docs/example/tb.sv", f"+{mode}"],
                cwd=self.tree.root, capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(process.returncode, 0, process.stderr)

    def test_outputs_match_the_fixtures(self) -> None:
        for mode in ("idle", "drive"):
            fixture = json.loads((FIXTURES / f"{mode}-code.json").read_text(encoding="utf-8"))
            coverage = self.tree.read(f"runs/example/{mode}-code.json")
            result = self.tree.read(f"runs/example/{mode}-code-result.json")
            if "sources" in coverage:
                # The fixtures predate the source names of 0.7.1 (P12 K1).
                fixture["sources"] = ["docs/example/fsm.sv", "docs/example/tb.sv"]
            if result["tool"]["version"] == "0.7.5":
                # The two cover directives no longer have extra zero-count statement rows.
                fixture["design"] = "46edc0be80bce23e17bb5d611096eaeae2e31b0ad83992458c53a2f20d206e65"
                for line in (12, 13):
                    fixture["code"]["points"].remove(dict(instance="tb.dut", kind="line", source=[0, line, 3],
                                                           ordinal=0, arm="", count=0))
            self.assertEqual(coverage, fixture, mode)
            fixture = json.loads((FIXTURES / f"{mode}-code-result.json").read_text(encoding="utf-8"))
            if "coverage_sha256" in result["files"]:
                # The 0.6.1 fixtures predate #280. Bind the new field to the exact output bytes.
                fixture["files"]["coverage_sha256"] = [sha256_file(self.tree.path(f"runs/example/{mode}-code.json"))]
            if "error_places" in result:
                # kirimasim #471 adds an empty array on successful simulation.
                fixture["error_places"] = []
            for key in ("tool", "timing"):
                result.pop(key), fixture.pop(key)
            self.assertEqual(result, fixture, mode)

    def test_toggle(self) -> None:
        process = subprocess.run(
            [KIRIMASIM, "--state=4", "--top=tb", "--code-coverage=line,branch,toggle",
             "--coverage=runs/example/idle-code.json", "--result=runs/example/idle-code-result.json",
             "docs/example/fsm.sv", "docs/example/tb.sv", "+idle"],
            cwd=self.tree.root, capture_output=True, text=True, timeout=300,
        )
        if process.returncode != 0 and "toggle" not in self.tree.path(IDLE).read_text(encoding="utf-8"):
            self.skipTest("この kirimasim は toggle を計測しません（P12 M3 は main 93613a0b 以降）")
        # The DUT's hi never rises in idle; tb's clock does (another instance, unselected).
        self.add_target(code_target("hi_rise", "toggle", [0, 2, 9], 0, "rise@0"))
        self.add_target(code_target("clk_fall", "toggle", [0, 1, 24], 1, "fall@0"))
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        self.assertEqual(self.classes()["hi_rise"], ("MISS", None))
        self.assertEqual(self.classes()["clk_fall"], ("HIT", None))
        self.assertEqual(self.classes()["if_en_true"], ("MISS", None))

    def test_scan_and_baseline(self) -> None:
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        self.assertEqual(self.classes()["if_en_false"], ("HIT", None))
        # The baseline rerun reproduces the code part too (with the waveform it adds for a proof).
        self.tree.edit(PLAN, lambda doc: doc.update(targets=doc["targets"][2:]))
        run = self.run_unr("analyze", PLAN, "--out", "out/analyze", "--rerun-baseline", "--kirimasim", KIRIMASIM)
        self.assertEqual(run.code, 4, run.stderr)
        baseline = self.documents("analyze")["report"]["analysis"]["baseline"]
        self.assertEqual(baseline["differences"], [])


if __name__ == "__main__":
    unittest.main()
