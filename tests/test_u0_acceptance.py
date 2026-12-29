"""Acceptance tests S01 to S15 of stage U0 (docs/acceptance.ja.md).

Every test works on a temporary copy of the example with the fixed inputs in
tests/fixtures/l0, and checks that no input file changes.
"""

from __future__ import annotations

import hashlib
import os
import unittest

from support import PLAN, ScanCase, is_hex64, sha256_file

IDLE = "runs/example/idle.json"
IDLE_RESULT = "runs/example/idle-result.json"
DRIVE = "runs/example/drive.json"

# Run the CLI and send SIGINT to the process just before writing sys.argv[1].
INTERRUPT_SCRIPT = """
import os, signal, sys
from kirimasim_unr import cli, report
real_write = report.write_file
def write_file(path, data):
    if path.name == sys.argv[1]:
        os.kill(os.getpid(), signal.SIGINT)
    real_write(path, data)
report.write_file = write_file
sys.exit(cli.main(sys.argv[2:]))
"""


def directive(kind: str, name: str, source: list[int], **counts: int) -> dict:
    return {"kind": kind, "name": name, "source": source, **counts}


def cover(name: str, source: list[int], attempts: int, successes: int, vacuous: int) -> dict:
    return directive("cover-property", name, source,
                     attempts=attempts, successes=successes, vacuous=vacuous)


def target(target_id: str, kind: str, label: str, source: list[int]) -> dict:
    return {"id": target_id, "kind": kind, "name": f"tb.dut.{label}", "source": source, "label": label}


def row(doc: dict, name: str) -> dict:
    return next(r for r in doc["directives"] if r["name"] == name)


class S01IdleScan(ScanCase):
    def test_s01_idle_scan_reports_two_misses(self) -> None:
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        report = docs["report"]
        self.assertEqual(report["selected"], 2)
        self.assertEqual(report["scan_counts"]["MISS"], 2)
        self.assertEqual(report["verdict_counts"]["NOT_RUN"], 2)
        self.assertEqual([(r["scan"], r["verdict"], r["reason"]) for r in report["results"]],
                         [("MISS", "NOT_RUN", "SCAN_ONLY")] * 2)
        self.assertEqual(report["unselected"], 0)
        self.assertEqual(docs["review"]["candidates"], [])
        _, points = self.by_id(docs)
        self.assertEqual(points["state_10"]["counters"], {"attempts": 4, "successes": 0, "vacuous": 0})
        self.assertEqual(points["state_11"]["source"], {"plan": [0, 13, 3], "coverage": [0, 13, 3]})
        self.assertEqual(report["simulation"]["plusargs"], ["+idle"])
        self.assertEqual(report["simulation"]["options"], ["--state=4"])
        self.assertEqual([w["code"] for w in report["warnings"]], ["SOURCE_CHANGE_NOT_DETECTABLE"])
        self.assertIn("MISS 2", run.stdout)


class S02DriveScan(ScanCase):
    def test_s02_drive_scan_reports_one_hit_and_one_miss(self) -> None:
        self.tree.use_mode("drive")
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        results, points = self.by_id(docs)
        self.assertEqual(results["state_10"]["scan"], "HIT")
        self.assertEqual(results["state_11"]["scan"], "MISS")
        self.assertEqual(points["state_10"]["counters"]["successes"], 1)
        self.assertEqual({r["verdict"] for r in results.values()}, {"NOT_RUN"})
        self.assertEqual(docs["report"]["simulation"]["plusargs"], ["+drive"])


class S03SelectedSubset(ScanCase):
    def test_s03_one_selected_point_with_reversed_rows(self) -> None:
        self.tree.use_mode("drive")
        self.assertEqual(self.scan("full").code, 0)
        self.tree.edit(PLAN, lambda doc: doc.update(targets=doc["targets"][:1]))
        self.tree.edit(DRIVE, lambda doc: doc.update(directives=doc["directives"][::-1]))
        run = self.scan("subset")
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0, "subset")
        report = docs["report"]
        self.assertEqual(report["selected"], 1)
        self.assertEqual(report["scan_counts"]["HIT"], 1)
        self.assertEqual(report["unselected"], 1)
        self.assertEqual(report["unselected_by_kind"]["directives"]["cover-property"], 1)
        full = self.by_id(self.documents("full"))[1]["state_10"]
        subset = self.by_id(docs)[1]["state_10"]
        for key in ("source", "counters", "point_key", "model_key"):
            self.assertEqual(subset[key], full[key], key)


class S04NoAttempt(ScanCase):
    def test_s04_zero_attempts_is_no_attempt_with_exit_4(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_10").update(attempts=0, successes=0, vacuous=0))
        run = self.scan()
        self.assertEqual(run.code, 4, run.stderr)
        docs = self.assert_complete(4)
        results, _ = self.by_id(docs)
        self.assertEqual((results["state_10"]["scan"], results["state_10"]["verdict"],
                          results["state_10"]["reason"]), ("NO_ATTEMPT", "NOT_RUN", "NO_ATTEMPT"))
        self.assertEqual(docs["report"]["scan_counts"]["MISS"], 1)
        self.assertEqual(docs["report"]["scan_counts"]["NO_ATTEMPT"], 1)
        self.assertIn("state_10: NO_ATTEMPT", run.stderr)


class S05VacuousOnly(ScanCase):
    def test_s05_vacuous_successes_are_a_miss_with_a_warning(self) -> None:
        # request |-> grant whose antecedent is always false.
        self.tree.edit(IDLE, lambda doc: doc["directives"].append(
            cover("tb.dut.cp_req", [0, 15, 3], attempts=4, successes=0, vacuous=4)))
        self.tree.edit(PLAN, lambda doc: doc["targets"].append(
            target("req_grant", "cover-property", "cp_req", [0, 15, 3])))
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        results, points = self.by_id(docs)
        self.assertEqual(results["req_grant"]["scan"], "MISS")
        self.assertEqual(results["req_grant"]["warnings"], ["VACUOUS_SUCCESSES_ONLY"])
        self.assertEqual(points["req_grant"]["counters"], {"attempts": 4, "successes": 0, "vacuous": 4})
        self.assertEqual(points["req_grant"]["warnings"], [{"code": "VACUOUS_SUCCESSES_ONLY", "vacuous": 4}])


class S06OutOfScope(ScanCase):
    def add_out_of_scope_items(self) -> None:
        def change(doc: dict) -> None:
            doc["instances"] = [{"id": [1, 0, 0, 0, 0], "type": "cg", "items": 3, "percentage": 25.0}]
            common = {"instance": [1, 0, 0, 0, 0], "source": [1, 20, 5], "at_least": 1, "weight": 1}
            doc["points"] = [
                dict(common, point=0, bin=0, kind="coverpoint-bin", label="cp_en", bins=2, hits=3),
                dict(common, point=0, bin=1, kind="coverpoint-bin", label="cp_en", bins=2, hits=0),
                dict(common, point=1, bin=0, kind="cross-bin", label="x_en", bins=1, hits=0),
            ]
            doc["unmeasured"] = [dict(common, point=2, kind="cross-bin", label="x_empty", bins=0,
                                      reason="no-bins")]
            doc["directives"].append(directive("cover-sequence", "tb.dut.cs_pair", [0, 16, 3],
                                               attempts=4, matches=2))
        self.tree.edit(IDLE, change)

    def test_s06_out_of_scope_items_only_add_to_unselected(self) -> None:
        self.add_out_of_scope_items()
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        report = docs["report"]
        self.assertEqual(report["scan_counts"]["MISS"], 2)
        self.assertEqual(report["unselected"], 5)
        self.assertEqual(report["unselected_by_kind"], {
            "directives": {"cover-property": 0, "cover-sequence": 1},
            "points": {"coverpoint-bin": 2, "cross-bin": 1, "coverpoint-default-bin": 0},
            "unmeasured": {"coverpoint-bin": 0, "cross-bin": 1},
            "code": {"line": 0, "branch": 0, "toggle": 0},
            "code_unmeasured": {"line": 0, "branch": 0, "toggle": 0},
        })

    def test_s06_selecting_a_cover_sequence_is_unsupported_with_exit_4(self) -> None:
        self.add_out_of_scope_items()
        self.tree.edit(PLAN, lambda doc: doc["targets"].append(
            target("pair", "cover-sequence", "cs_pair", [0, 16, 3])))
        run = self.scan()
        self.assertEqual(run.code, 4, run.stderr)
        docs = self.assert_complete(4)
        results, points = self.by_id(docs)
        self.assertEqual((results["pair"]["scan"], results["pair"]["verdict"], results["pair"]["reason"]),
                         ("UNSUPPORTED", "UNSUPPORTED", "UNSUPPORTED_KIND"))
        self.assertEqual(points["pair"]["counters"], {"attempts": 4, "matches": 2})
        self.assertEqual(docs["report"]["unselected_by_kind"]["directives"]["cover-sequence"], 0)

    def test_s06_selecting_a_bin_is_unsupported_with_exit_4(self) -> None:
        self.add_out_of_scope_items()
        self.tree.edit(PLAN, lambda doc: doc["targets"].append(
            target("en_bin", "coverpoint-bin", "cp_en", [1, 20, 5])))
        run = self.scan()
        self.assertEqual(run.code, 4, run.stderr)
        docs = self.assert_complete(4)
        results, points = self.by_id(docs)
        self.assertEqual(results["en_bin"]["scan"], "UNSUPPORTED")
        # U0 cannot tell which bin rows the target selects: they stay in the
        # unselected counts, and both the point and the report say so.
        self.assertEqual(docs["report"]["unselected"], 5)
        self.assertEqual(results["en_bin"]["warnings"], ["UNSELECTED_MAY_INCLUDE_TARGET"])
        self.assertEqual(points["en_bin"]["warnings"],
                         [{"code": "UNSELECTED_MAY_INCLUDE_TARGET", "kind": "coverpoint-bin"}])
        warning = next(w for w in docs["report"]["warnings"] if w["code"] == "UNSELECTED_MAY_INCLUDE_TARGET")
        self.assertEqual(warning["ids"], ["en_bin"])
        self.assertNotIn("UNSELECTED_MAY_INCLUDE_TARGET", [w["code"] for w in docs["report"]["warnings"]
                                                         if w is not warning])


class S07Mapping(ScanCase):
    def test_s07_same_tail_name_in_another_instance_keeps_the_mapping(self) -> None:
        self.tree.edit(IDLE, lambda doc: doc["directives"].append(
            cover("tb.dut2.cp_10", [0, 12, 3], attempts=4, successes=4, vacuous=0)))
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        results, points = self.by_id(docs)
        self.assertEqual(results["state_10"]["scan"], "MISS")
        self.assertEqual(points["state_10"]["counters"]["successes"], 0)
        self.assertEqual(docs["report"]["unselected"], 1)

    def assert_mapping_error(self, reason: str) -> None:
        run = self.scan()
        self.assertEqual(run.code, 2, run.stderr)
        docs = self.assert_complete(2)
        results, points = self.by_id(docs)
        self.assertEqual((results["state_10"]["scan"], results["state_10"]["verdict"],
                          results["state_10"]["reason"]), ("MAPPING_ERROR", "MAPPING_ERROR", reason))
        self.assertIsNone(points["state_10"]["point_key"])
        self.assertIsNone(points["state_10"]["counters"])
        self.assertEqual(results["state_11"]["scan"], "MISS")
        self.assertIn("state_10: MAPPING_ERROR", run.stderr)

    def test_s07_missing_point_is_a_mapping_error(self) -> None:
        self.tree.edit(IDLE, lambda doc: doc.update(directives=[
            cover("tb.dut2.cp_10", [0, 12, 3], attempts=4, successes=0, vacuous=0),
            row(doc, "tb.dut.cp_11")]))
        self.assert_mapping_error("NOT_FOUND")

    def test_s07_shifted_line_is_a_mapping_error(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_10").update(source=[0, 14, 3]))
        self.assert_mapping_error("SOURCE_MISMATCH")

    def test_s07_shifted_column_is_a_mapping_error(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_10").update(source=[0, 12, 5]))
        self.assert_mapping_error("SOURCE_MISMATCH")

    def test_s07_different_kind_is_a_mapping_error(self) -> None:
        def change(doc: dict) -> None:
            doc["directives"][0] = directive("cover-sequence", "tb.dut.cp_10", [0, 12, 3],
                                             attempts=4, matches=0)
        self.tree.edit(IDLE, change)
        self.assert_mapping_error("KIND_MISMATCH")


class S08RejectedPlans(ScanCase):
    """Each broken input is rejected on its own with exit code 2."""

    PLAN_CASES = [
        ("empty targets", lambda d: d.update(targets=[]), "targets"),
        ("duplicate id", lambda d: d["targets"][1].update(id="state_10"), "targets[1].id"),
        ("same point twice", lambda d: d["targets"].append(dict(d["targets"][0], id="again")), "targets[2]"),
        ("unknown version", lambda d: d.update(schema="kirimasim-unr.plan/2"), "schema"),
        ("unknown item", lambda d: d.update(extra=1), "extra"),
        ("missing field", lambda d: d["formal"].pop("depth"), "formal.depth"),
        ("negative", lambda d: d["targets"][0]["source"].__setitem__(1, -12), "targets[0].source[1]"),
        ("boolean as integer", lambda d: d["formal"].update(depth=True), "formal.depth"),
        ("over 64 bits", lambda d: d["formal"].update(timeout_s=1 << 64), "formal.timeout_s"),
        ("inputs missing", lambda d: d["formal"].pop("inputs"), "formal.inputs"),
        ("input name twice", lambda d: d["formal"]["inputs"].append({"name": "en", "width": 1}),
         "formal.inputs[1].name"),
        ("input named as the clock", lambda d: d["formal"].update(inputs=[{"name": "clk", "width": 1}]),
         "formal.inputs[0].name"),
        ("input width 0", lambda d: d["formal"]["inputs"][0].update(width=0), "formal.inputs[0].width"),
    ]

    def test_s08_each_broken_plan_is_rejected(self) -> None:
        original = self.tree.path(PLAN).read_text(encoding="utf-8")
        for name, change, field in self.PLAN_CASES:
            with self.subTest(name):
                self.tree.path(PLAN).write_text(original, encoding="utf-8")
                self.tree.edit(PLAN, change)
                self.assert_rejected(self.scan(), 2, f"計画 {PLAN}: {field}: ")

    def test_s08_duplicate_json_key_is_rejected(self) -> None:
        self.tree.edit_text(PLAN, '"depth": 3,', '"depth": 3,\n    "depth": 3,')
        self.assert_rejected(self.scan(), 2, f"計画 {PLAN}", "'depth' が重複")

    def test_s08_counter_over_64_bits_is_rejected(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_11").update(attempts=1 << 64))
        self.assert_rejected(self.scan(), 2, "カバレッジ ../../runs/example/idle.json: directives[1].attempts")

    def test_s08_negative_counter_is_rejected(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_11").update(vacuous=-1))
        self.assert_rejected(self.scan(), 2, "directives[1].vacuous: 負の値です")

    def test_s08_boolean_counter_is_rejected(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_11").update(successes=False))
        self.assert_rejected(self.scan(), 2, "directives[1].successes: 真偽値")


class S09RejectedRuns(ScanCase):
    """Results whose run conditions cannot be confirmed are not used."""

    RESULT_CASES = [
        ("end reason", lambda d: d["end"].update(reason="stop"), "end.reason"),
        ("failed assertion with --fail-on-error",
         lambda d: (d.update(exit_code=1), d["reports"].update(error=1, assertion_failures=1)), "exit_code"),
        ("interrupted", lambda d: (d.update(exit_code=130), d["end"].update(reason="interrupted")),
         "exit_code"),
        ("not simulated", lambda d: d.update(stage="elaboration"), "stage"),
        ("other top", lambda d: d["args"].__setitem__(1, "--top=other"), "--top=other"),
        ("assertion failures with exit 0", lambda d: d["reports"].update(error=3, assertion_failures=3),
         "reports.error"),
        ("assertion failures only", lambda d: d["reports"].update(assertion_failures=3),
         "reports.assertion_failures"),
        ("error report with exit 0", lambda d: d["reports"].update(error=1), "reports.error"),
        ("unknown assertion count", lambda d: d["reports"].update(assertion_failures=None),
         "reports.assertion_failures"),
        ("option outside the base form", lambda d: d["args"].insert(0, "-DWIDE"), "-DWIDE"),
        # U3 accepts --code-coverage; its kinds must be known and distinct, and a scope needs it.
        ("unknown code coverage kind", lambda d: d["args"].insert(0, "--code-coverage=line,unknown"),
         "--code-coverage=line,unknown"),
        ("code coverage kind twice", lambda d: d["args"].insert(0, "--code-coverage=line,line"),
         "--code-coverage=line,line"),
        ("coverage scope without code coverage", lambda d: d["args"].insert(0, "--coverage-scope=tb.dut"),
         "--coverage-scope"),
        ("flag with a value", lambda d: d["args"].insert(0, "--fail-on-error=1"), "--fail-on-error=1"),
        ("value option without a value", lambda d: d["args"].insert(0, "--seed"), "--seed"),
        ("seed not decimal", lambda d: (d["args"].insert(0, "--seed=0x5"), d.update(seed=5)), "--seed=0x5"),
        ("seed over 64 bits", lambda d: d["args"].insert(0, f"--seed={1 << 64}"), "2^64 未満"),
        ("seed differs from --seed", lambda d: d["args"].insert(0, "--seed=5"), "seed: 0 で"),
        ("seed without --seed", lambda d: d.update(seed=5), "--seed がない"),
        ("seed twice", lambda d: (d["args"].insert(0, "--seed=5"), d["args"].insert(0, "--seed=5"),
                                  d.update(seed=5)), "--seed が2回"),
        ("two-state run", lambda d: d["args"].__setitem__(0, "--state=2"), "--state=2"),
        ("other coverage file", lambda d: d["files"].update(coverage=["runs/example/other.json"]),
         "files.coverage"),
        ("empty result", None, "空のファイル"),
    ]

    def test_s09_each_unusable_run_is_rejected(self) -> None:
        original = self.tree.path(IDLE_RESULT).read_text(encoding="utf-8")
        for name, change, needle in self.RESULT_CASES:
            with self.subTest(name):
                self.tree.path(IDLE_RESULT).write_text("" if change is None else original, encoding="utf-8")
                if change is not None:
                    self.tree.edit(IDLE_RESULT, change)
                self.assert_rejected(self.scan(), 2, f"結果ファイル ../../{IDLE_RESULT}", needle)

    def test_s09_seed_and_fail_on_error_are_accepted_and_recorded(self) -> None:
        def change(d: dict) -> None:
            d["args"][1:1] = ["--seed=18446744073709551615", "--fail-on-error"]
            d["seed"] = (1 << 64) - 1
        self.tree.edit(IDLE_RESULT, change)
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        simulation = self.assert_complete(0)["report"]["simulation"]
        self.assertEqual(simulation["seed"], (1 << 64) - 1)
        self.assertEqual(simulation["options"],
                         ["--state=4", "--seed=18446744073709551615", "--fail-on-error"])

    def test_s09_result_with_the_same_file_name_in_another_directory(self) -> None:
        archive = self.tree.path("archive")
        archive.mkdir()
        os.replace(self.tree.path(IDLE_RESULT), archive / "idle-result.json")
        self.tree.edit(PLAN, lambda d: d["simulation"].update(result="../../archive/idle-result.json"))
        self.assert_rejected(self.scan(), 2, "ファイル名だけが同じ別のディレクトリ")

    def test_s09_different_dut_sources(self) -> None:
        self.tree.path("docs/example/other.sv").write_text("module other; endmodule\n", encoding="utf-8")
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].__setitem__(4, "docs/example/other.sv"))
        self.assert_rejected(self.scan(), 2, "docs/example/other.sv", "simulation.sources[0]")

    def test_s09_single_unit_requires_dut_first(self) -> None:
        def reverse(doc: dict) -> None:
            args = doc["args"]
            args[4], args[5] = args[5], args[4]
            args.insert(0, "--single-unit")

        self.tree.edit(IDLE_RESULT, reverse)
        self.tree.edit(PLAN, lambda d: d["simulation"]["sources"].reverse())
        self.assert_rejected(self.scan(), 2, "--single-unit", "先頭")

    def test_s09_missing_source_in_args(self) -> None:
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].remove("docs/example/tb.sv"))
        self.assert_rejected(self.scan(), 2, "ソースが 1 個")


class S10WorkingDirectories(ScanCase):
    def keys(self, name: str) -> list:
        return [(p["id"], p["point_key"], p["counters"]) for p in self.documents(name)["points"]["points"]]

    def test_s10_scan_from_another_directory(self) -> None:
        self.assertEqual(self.scan("root").code, 0)
        run = self.run_unr("scan", "example/plan.json", "--out", "../out/elsewhere",
                           cwd=self.tree.path("docs"))
        self.assertEqual(run.code, 0, run.stderr)
        self.assert_complete(0, "elsewhere")
        self.assertEqual(self.keys("elsewhere"), self.keys("root"))

    def test_s10_plan_given_as_absolute_path(self) -> None:
        run = self.run_unr("scan", str(self.tree.path(PLAN)), "--out", "out/absolute")
        self.assertEqual(run.code, 0, run.stderr)

    def test_s10_relative_result_with_dot_segment(self) -> None:
        def change(d: dict) -> None:
            d["args"][3] = "--result=./runs/example/idle-result.json"
        self.tree.edit(IDLE_RESULT, change)
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)

    def test_s10_all_absolute_arguments(self) -> None:
        root = self.tree.root

        def change(d: dict) -> None:
            d["args"] = ["--state=4", "--top=tb", f"--coverage={root / IDLE}", f"--result={root / IDLE_RESULT}",
                         str(root / "docs/example/fsm.sv"), str(root / "docs/example/tb.sv"), "+idle"]
            d["files"]["coverage"] = [str(root / IDLE)]
        self.tree.edit(IDLE_RESULT, change)
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)

    def test_s10_absolute_result_with_relative_sources_is_rejected(self) -> None:
        absolute = self.tree.root / IDLE_RESULT
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].__setitem__(3, f"--result={absolute}"))
        self.assert_rejected(self.scan(), 2, "実行場所が一意に分かりません")

    def test_s10_result_argument_with_parent_segment_is_rejected(self) -> None:
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].__setitem__(
            3, "--result=../work/runs/example/idle-result.json"))
        self.assert_rejected(self.scan(), 2, "一意に復元できません")


class S10PathWithSpaces(ScanCase):
    directory_name = "work dir with spaces"

    def test_s10_paths_with_spaces(self) -> None:
        run = self.scan("with space")
        self.assertEqual(run.code, 0, run.stderr)
        self.assert_complete(0, "with space")
        self.assertEqual(self.documents("with space")["report"]["scan_counts"]["MISS"], 2)


class S11Output(ScanCase):
    def test_s11_existing_output_directory_is_left_unchanged(self) -> None:
        out = self.out()
        out.mkdir(parents=True)
        (out / "keep.txt").write_text("previous\n", encoding="utf-8")
        run = self.scan()
        self.assertEqual(run.code, 2, run.stderr)
        self.assertIn("既にあります", run.stderr)
        self.assertEqual([p.name for p in out.iterdir()], ["keep.txt"])
        self.assertEqual((out / "keep.txt").read_text(encoding="utf-8"), "previous\n")

    def test_s11_existing_output_file_is_left_unchanged(self) -> None:
        out = self.out()
        out.parent.mkdir(parents=True)
        out.write_text("a file\n", encoding="utf-8")
        run = self.scan()
        self.assertEqual(run.code, 2, run.stderr)
        self.assertEqual(out.read_text(encoding="utf-8"), "a file\n")

    def test_s11_interrupt_leaves_no_manifest(self) -> None:
        """A real SIGINT while an output file is being written.

        The scan sends SIGINT to itself just before writing the named file,
        because a Ctrl-C from the keyboard cannot be timed to land inside a
        scan that takes a fraction of a second. tests/README.md has the manual steps.
        """
        for name in ("report.json", "manifest.json"):
            with self.subTest(name):
                out = f"interrupted-{name.split('.')[0]}"
                run = self.run_python(INTERRUPT_SCRIPT, name, "scan", PLAN, "--out", f"out/{out}")
                self.assertEqual(run.code, 130, run.stderr)
                self.assertIn("中断しました", run.stderr)
                files = {p.name for p in self.out(out).iterdir()}
                self.assertNotIn("manifest.json", files)
                self.assertFalse(any(f.endswith(".tmp") for f in files), files)


class S12Keys(ScanCase):
    def keys(self, name: str) -> dict[str, tuple[str, str, str]]:
        return {p["id"]: (p["point_key"], p["model_key"], p["run_key"])
                for p in self.documents(name)["points"]["points"]}

    def assert_changed(self, before: dict, after: dict, model: bool) -> None:
        for point_id, (point, old_model, old_run) in before.items():
            new_point, new_model, new_run = after[point_id]
            self.assertEqual(new_point, point)
            self.assertNotEqual(new_run, old_run)
            if model:
                self.assertNotEqual(new_model, old_model)
            else:
                self.assertEqual(new_model, old_model)

    def test_s12_keys_follow_their_parts(self) -> None:
        self.assertEqual(self.scan("first").code, 0)
        self.assertEqual(self.scan("second").code, 0)
        base = self.keys("first")
        self.assertEqual(self.keys("second"), base, "出力先だけでキーが変わりました")
        self.assertTrue(all(is_hex64(k) for keys in base.values() for k in keys))
        plan_text = self.tree.path(PLAN).read_text(encoding="utf-8")
        dut_text = self.tree.path("docs/example/fsm.sv").read_text(encoding="utf-8")

        cases = [
            ("depth", False, lambda: self.tree.edit(PLAN, lambda d: d["formal"].update(depth=5))),
            ("timeout", False, lambda: self.tree.edit(PLAN, lambda d: d["formal"].update(timeout_s=90))),
            ("backends", False, lambda: self.tree.edit(PLAN, lambda d: d["formal"].update(backends=["informal"]))),
            ("rtl", True, lambda: self.tree.edit_text("docs/example/fsm.sv", "hi <= !hi && lo;", "hi <= lo;")),
            ("assumptions", True,
             lambda: self.tree.edit(PLAN, lambda d: d["formal"].update(assumptions=["as_en"]))),
            ("inputs", True,
             lambda: self.tree.edit(PLAN, lambda d: d["formal"]["inputs"].append({"name": "rst", "width": 1}))),
        ]
        for name, model, change in cases:
            with self.subTest(name):
                self.tree.path(PLAN).write_text(plan_text, encoding="utf-8")
                self.tree.path("docs/example/fsm.sv").write_text(dut_text, encoding="utf-8")
                change()
                run = self.scan(name)
                self.assertEqual(run.code, 0, run.stderr)
                self.assert_changed(base, self.keys(name), model)


class S13Counters(ScanCase):
    def test_s13_successes_and_vacuous_above_attempts(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_10").update(successes=3, vacuous=2))
        self.assert_rejected(self.scan(), 2, "directives[0]", "attempts 4 を超えます")

    def test_s13_success_without_attempts(self) -> None:
        self.tree.edit(IDLE, lambda doc: row(doc, "tb.dut.cp_10").update(attempts=0, successes=1))
        self.assert_rejected(self.scan(), 2, "directives[0]", "attempts=0 なのに successes=1")


class S14ChangedSource(ScanCase):
    def test_s14_source_changed_after_simulation_is_not_detected(self) -> None:
        self.tree.edit_text("docs/example/fsm.sv", "lo <= !hi && !lo;", "lo <= !hi;")
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        hashes = {(i["role"], i["path"]): i["sha256"] for i in docs["manifest"]["inputs"]}
        changed = sha256_file(self.tree.path("docs/example/fsm.sv"))
        self.assertEqual(hashes[("formal-source", "fsm.sv")], changed)
        self.assertEqual(hashes[("simulation-source", "fsm.sv")], changed)
        self.assertIn("SOURCE_CHANGE_NOT_DETECTABLE", [w["code"] for w in docs["report"]["warnings"]])


class S15SourceFileNumbers(ScanCase):
    def test_s15_file_number_change_is_a_warning(self) -> None:
        self.tree.edit_text("docs/example/tb.sv", "logic clk, en;", "logic clk = 1'b0, en;")
        new_design = hashlib.sha256(b"fixture: tb.sv with clk = 1'b0").hexdigest()

        def change(doc: dict) -> None:
            doc["design"] = new_design
            row(doc, "tb.dut.cp_10")["source"] = [1, 12, 3]
            row(doc, "tb.dut.cp_11")["source"] = [1, 13, 3]
        self.tree.edit(IDLE, change)
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.assert_complete(0)
        results, points = self.by_id(docs)
        for point_id, line in (("state_10", 12), ("state_11", 13)):
            self.assertEqual(results[point_id]["scan"], "MISS")
            self.assertEqual(results[point_id]["warnings"], ["SOURCE_FILE_NUMBER_CHANGED"])
            self.assertEqual(points[point_id]["source"], {"plan": [0, line, 3], "coverage": [1, line, 3]})
            self.assertEqual(points[point_id]["warnings"],
                             [{"code": "SOURCE_FILE_NUMBER_CHANGED", "plan": 0, "coverage": 1}])

    def test_s15_two_rows_with_the_same_kind_and_name(self) -> None:
        self.tree.edit(IDLE, lambda doc: doc["directives"].append(
            cover("tb.dut.cp_10", [1, 12, 3], attempts=4, successes=0, vacuous=0)))
        run = self.scan()
        self.assertEqual(run.code, 2, run.stderr)
        results, _ = self.by_id(self.assert_complete(2))
        self.assertEqual((results["state_10"]["scan"], results["state_10"]["reason"]),
                         ("MAPPING_ERROR", "DUPLICATE_NAME"))


if __name__ == "__main__":
    unittest.main()
