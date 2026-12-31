"""U5 C14. Named functional-1 bins need both their construction ID and their threshold."""

from itertools import product
import os
import shutil
import subprocess
import unittest

from kirimasim_unr.scan import prepare
from support import PLAN, REPO, ScanCase

IDLE = "runs/example/idle.json"
EXAMPLE = "docs/example-u5/plan.json"
SIM = os.environ.get("KIRIMASIM", "")


class BinSelection(ScanCase):
    def setUp(self):
        super().setUp()
        instance = [0, 7, 0, 0, 0]
        target = {"id": "low", "kind": "coverpoint-bin", "name": "tb.observations", "source": [0, 7, 5],
                  "bin": {"instance": instance, "point": 0, "index": 0, "label": "gated",
                          "name": "low", "at_least": 2}}
        plan = self.tree.read(PLAN)
        plan["simulation"]["source_names"] = ["tb.sv", "fsm.sv"]
        plan["targets"] = [target]
        self.tree.write(PLAN, plan)
        self.tree.edit(IDLE, lambda d: d.update(
            sources=["tb.sv", "fsm.sv"], directives=[],
            instances=[dict(id=instance, type="tb.observations", items=1, percentage=0)],
            points=[dict(instance=instance, point=0, bin=0, kind="coverpoint-bin", label="gated", name="low",
                         source=[0, 7, 5], bins=1, at_least=2, weight=1, hits=1)]))

    def check(self, name, code=0):
        run = self.scan(out=name)
        self.assertEqual(run.code, code, run.stderr)
        return self.assert_complete(code, name)

    def test_threshold_and_unselected(self):
        docs = self.check("once")
        row = docs["points"]["points"][0]
        self.assertEqual((row["scan"], row["counters"]["hits"], row["counters"]["at_least"]), ("MISS", 1, 2))
        self.assertEqual(docs["report"]["unselected"], 0)
        self.tree.edit(IDLE, lambda d: d["points"][0].update(hits=2))
        twice = self.check("twice")["points"]["points"][0]
        self.assertEqual(twice["scan"], "HIT")
        self.assertEqual(twice["point_key"], row["point_key"])
        self.assertNotEqual(twice["run_key"], row["run_key"])

    def test_opaque_id_and_name_are_both_required(self):
        def another(d):
            new = [0, 7, 0, 0, 1]
            d["instances"].append(dict(d["instances"][0], id=new))
            d["points"].insert(0, dict(d["points"][0], instance=new, hits=6))
        self.tree.edit(IDLE, another)
        docs = self.check("one")
        self.assertEqual(docs["report"]["unselected"], 1)
        self.assertEqual(docs["points"]["points"][0]["scan"], "MISS")
        self.tree.edit(PLAN, lambda d: d["targets"][0]["bin"]["instance"].__setitem__(4, 1))
        other = self.check("other")["points"]["points"][0]
        self.assertEqual(other["scan"], "HIT")
        for k in ("point_key", "model_key"):
            self.assertNotEqual(other[k], docs["points"]["points"][0][k])

    def test_catalog_disagreements_leave_the_row_unselected(self):
        original = self.tree.read(IDLE)
        for name, edit, reason in (
            ("unnamed", lambda d: d["points"][0].pop("name"), "BIN_DEFINITION_MISMATCH"),
            ("group", lambda d: d["instances"][0].update(type="tb.other"), "BIN_DEFINITION_MISMATCH"),
            ("label", lambda d: d["points"][0].update(label="inverse"), "BIN_DEFINITION_MISMATCH"),
            ("limit", lambda d: d["points"][0].update(at_least=1), "BIN_DEFINITION_MISMATCH"),
            ("name", lambda d: d["points"][0].update(name="high"), "BIN_DEFINITION_MISMATCH"),
            ("file", lambda d: d["sources"].reverse(), "SOURCE_MISMATCH"),
            ("old", lambda d: d.pop("sources"), "SOURCE_MISMATCH"),
            ("kind", lambda d: d["points"][0].update(kind="cross-bin"), "KIND_MISMATCH"),
            ("duplicate", lambda d: d["points"].append(d["points"][0]), "DUPLICATE_NAME"),
        ):
            with self.subTest(name=name):
                self.tree.write(IDLE, original)
                self.tree.edit(IDLE, edit)
                docs = self.check(name, 2)
                self.assertEqual(docs["points"]["points"][0]["reason"], reason)
                self.assertEqual(docs["report"]["unselected"], len(self.tree.read(IDLE)["points"]))

    def test_duplicate_selector_even_if_metadata_differs(self):
        def add(d):
            row = d["targets"][0]
            d["targets"].append(dict(row, id="other", bin=dict(row["bin"], name="high")))
        self.tree.edit(PLAN, add)
        self.assert_rejected(self.scan(), 2, "二重")

    def test_invalid_selector(self):
        original = self.tree.read(PLAN)
        for fields in ({"point": True}, {"index": -1}, {"instance": [0, 1, 2, 3]}, {"name": ""}, {"at_least": 0}):
            with self.subTest(fields=fields):
                self.tree.write(PLAN, original)
                self.tree.edit(PLAN, lambda d: d["targets"][0]["bin"].update(fields))
                self.assert_rejected(self.scan(), 2, "bin")

    def test_default_is_not_a_regular_bin(self):
        def select_default(plan):
            target = plan["targets"][0]
            target.update(kind="coverpoint-default-bin")
            target["bin"].update(index=1, name="rest")
        self.tree.edit(PLAN, select_default)
        self.tree.edit(IDLE, lambda d: d["points"].append(
            dict(d["points"][0], bin=1, name="rest", kind="coverpoint-default-bin", hits=3)))
        self.assertEqual(self.check("default", 4)["points"]["points"][0]["reason"], "DEFAULT_BIN")

    def test_missing_or_inconsistent_sibling_bins(self):
        original = self.tree.read(IDLE)
        for name, edit in (
            ("items", lambda d: d["instances"][0].update(items=2)),
            ("large", lambda d: d["points"][0].update(bins=2**32 - 1)),
            ("outside", lambda d: d["points"].append(dict(d["points"][0], bin=1))),
            ("conflict", lambda d: d["points"].append(dict(d["points"][0], bin=1, bins=2))),
            ("threshold", lambda d: d["points"].append(
                dict(d["points"][0], kind="coverpoint-default-bin", bin=1, at_least=1))),
        ):
            with self.subTest(name=name):
                self.tree.write(IDLE, original)
                self.tree.edit(IDLE, edit)
                docs = self.check(name, 2)
                self.assertEqual(docs["points"]["points"][0]["reason"], "BIN_DEFINITION_MISMATCH")
                self.assertEqual(docs["report"]["unselected"], len(self.tree.read(IDLE)["points"]))


@unittest.skipUnless(os.access(SIM, os.X_OK), "未実施: KIRIMASIM に bin 名を出力する本体を指定")
class Functional(ScanCase):
    fixtures = False

    def setUp(self):
        super().setUp()
        shutil.copytree(REPO / "docs/example-u5", self.tree.path("docs/example-u5"))
        self.tree.path("runs/example-u5").mkdir()

    def measure(self, mode):
        base = "runs/example-u5/" + mode
        run = subprocess.run([SIM, "--top=tb", "--state=4", f"--coverage={base}.json",
                              f"--result={base}-result.json", "docs/example-u5/pulse.sv",
                              "docs/example-u5/tb.sv", "+" + mode],
                             cwd=self.tree.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        coverage = self.tree.read(base + ".json")
        if "name" not in coverage["points"][0]:
            self.skipTest("この本体の functional-1 には bin 名がありません")
        # Construction sites are design-local. Use this elaboration's actual ID.
        self.assertEqual(len(coverage["instances"]), 1)
        plan = self.tree.read(EXAMPLE)
        plan["simulation"].update(coverage="../../" + base + ".json", result="../../" + base + "-result.json")
        for row in plan["targets"]:
            row["bin"]["instance"] = coverage["instances"][0]["id"]
        self.tree.write(EXAMPLE, plan)

    def test_c14_gating_threshold_and_same_sample_cross(self):
        for mode, hits, reached in (("disabled", [0, 0, 0, 4, 0, 0, 0, 0], 1),
                                    ("once", [1, 1, 1, 3, 0, 1, 1, 0], 4),
                                    ("twice", [2, 2, 2, 2, 0, 2, 2, 0], 6)):
            with self.subTest(mode=mode):
                self.measure(mode)
                run = self.scan(mode, EXAMPLE)
                self.assertEqual(run.code, 0, run.stderr)
                docs = self.assert_complete(0, mode, EXAMPLE)
                rows = docs["points"]["points"]
                self.assertEqual([r["counters"]["hits"] for r in rows], hits)
                self.assertEqual(sum(r["scan"] == "HIT" for r in rows), reached)
                self.assertEqual(docs["report"]["unselected"], 0)
                self.assertEqual(len({r["point_key"] for r in rows}), 8)
                self.assertEqual(len({r["model_key"] for r in rows}), 8)
                self.assertEqual([rows[i]["scan"] for i in (4, 7)], ["MISS", "MISS"])

    def test_c14_all_four_state_prefixes(self):
        self.measure("once")
        first = {}
        design = self.tree.read("runs/example-u5/once.json")["design"]
        for length in range(5):
            for values in product("01xz", repeat=length):
                word = "".join(values)
                with self.subTest(word=word):
                    run = subprocess.run([SIM, "--top=tb", "--state=4", "--coverage=runs/example-u5/once.json",
                                          "--result=runs/example-u5/once-result.json", "docs/example-u5/pulse.sv",
                                          "docs/example-u5/tb.sv", "+stim=" + word.ljust(4, "0"), f"+edges={length}"],
                                         cwd=self.tree.root, capture_output=True, text=True, timeout=30)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    measured = prepare(str(self.tree.path(EXAMPLE)))
                    self.assertEqual(measured.coverage.design, design)
                    # Sample before each edge. An unknown enable neither
                    # samples gated nor takes the 'if' in the DUT.
                    q, hits = 0, [0] * 8
                    for en in values:
                        hits[2 + (1 - q)] += 1
                        if en == "1":
                            hits[q] += 1
                            hits[5 + q] += 1
                            q ^= 1
                    self.assertEqual([p.bin_row.hits for p in measured.points], hits)
                    for i, point in enumerate(measured.points):
                        reached = hits[i] >= (2 if i < 2 else 1)
                        self.assertEqual(point.scan, "HIT" if reached else "MISS")
                        if reached:
                            first.setdefault(point.target.id, word)
        self.assertEqual(first, {"gated_low": "111", "gated_high": "1111", "inverse_low": "10",
                                 "inverse_high": "0", "pairs_low_high": "1", "pairs_high_low": "11"})

    def test_no_formal_claim_about_the_bench(self):
        self.measure("once")
        self.extra_env = {"FORK": "", "NATIVE": ""}
        run = self.run_unr("analyze", EXAMPLE, "--rerun-baseline", "--out", "out/analysis")
        self.assertEqual(run.code, 4, run.stderr)
        docs = self.documents("analysis")
        self.assertEqual(docs["review"]["candidates"], [])
        results, _ = self.by_id(docs)
        self.assertEqual(results["gated_low"]["reason"], "NO_FORMAL_TARGET")
        self.assertIn("1/2", results["gated_low"]["message"])
        self.assertEqual(results["pairs_high_low"]["reason"], "ALREADY_HIT")
