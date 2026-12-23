"""Properties in generate blocks (issue #2): their names in the plan, the reports and the shell, and their screening.

``Reports`` runs with the fakes. ``Real`` needs KIRIMASIM, FORK (for the
upstream shell next to it), NATIVE and PROOF_TOOLS and is skipped without them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from typing import Any

from support import PLAN, REPO, ScanCase
from test_u2b import ProofCase

from kirimasim_unr import screen
from kirimasim_unr.plan import PROPERTY

TOOLS = {name: os.environ.get(name, "") for name in ("KIRIMASIM", "FORK", "NATIVE", "PROOF_TOOLS")}
CHECKED = ("UNREACHABLE", "CERTIFICATE_CHECKED")
REACHED = ("REACHABLE", "WITNESS_REPLAYED")
PATHS = ("counts[2].cp", "counts[-1].cp", "g.h[0].cp", "u.cs")


class Names(unittest.TestCase):
    def test_paths(self) -> None:
        for name in ("cp", *PATHS):
            self.assertTrue(PROPERTY.fullmatch(name), name)
        for name in ("", ".cp", "g.", "g..cp", "g[2]cp", "g[02].cp", "g[-0].cp", "g[k].cp", "g[1][2].cp", "cp[2]",
                     "g[2] .cp", "g[2].cp\n", "\\g[2] .cp", "g[2].*", "g/cp"):
            self.assertFalse(PROPERTY.fullmatch(name), name)


class Block(unittest.TestCase):
    """The text check of a target with a path: a generate block of the top, under the top's own clock."""

    def check(self, body: str, before: str = "", after: str = "", label: str = "g[0].cp") -> tuple[bool, str]:
        text = f"{before}module dut (input logic clk, input logic en);\n{body}\nendmodule\n{after}"
        place = text.index("cp: cover")
        line = text.count("\n", 0, place) + 1
        column = len(text[text.rfind("\n", 0, place) + 1:place].encode()) + 1
        found = screen.check_cover(text, line, column, label, "clk", "dut")
        self.assertEqual(found.single_sample, not found.message, found)
        return found.single_sample, "" if found.single_sample else found.reason

    COVER = "cp: cover property (@(posedge clk) en);"

    def test_accepted(self) -> None:
        loop = "for (genvar k = 0; k < 2; k++) begin : g\n"
        cases = {
            "loop": loop + self.COVER + "\nend",
            "after a comment": loop + "/* 日本語 clk */ " + self.COVER + " // logic clk;\nend",
            "without begin": "if (1) " + self.COVER,
            "else": "if (0) begin : a end else begin : g " + self.COVER + " end",
            "case": "case (2) 2: begin : g " + self.COVER + " end endcase",
            "nested": loop + "if (k == 0) begin : h " + self.COVER + " end end",
            "region": "generate " + loop + self.COVER + " end endgenerate",
            "uses of the clock": loop + "logic q; always_ff @(posedge clk) q <= en; sub u (.clk(clk), .d(q)); "
                                        "sub v (.clk, .d(q)); sub w (clk, q);\n" + self.COVER + " end",
            "conditional text": "`ifdef A_NAME_LONGER_THAN_THE_REST_OF_THE_BLOCK_AFTER_THE_COVER\n" + loop
                                + "`ifndef A\n" + self.COVER + "\n`else\nlogic a;\n`endif\nend\n"
                                "`endif",
            "string": loop + 'initial $display("logic clk;");\n' + self.COVER + " end",
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.assertEqual(self.check(body), (True, ""))
        with self.subTest("macro"):
            self.assertEqual(self.check(loop + "`REG(q)\n" + self.COVER + " end",
                                        "`define REG(x) logic x; always_ff @(posedge clk) x <= en;\n"), (True, ""))
        with self.subTest("bind of the top"):
            self.assertEqual(self.check(loop + self.COVER + " end", after="bind dut chk c (.*);\n"), (True, ""))

    def test_other_clock(self) -> None:
        # A generate block can have a name of its own for the clock: the same text then samples another signal.
        hidden = {
            "variable": "logic clk; assign clk = en;",
            "later in a list": "logic a, clk;",
            "vector": "logic [1:0] clk;",
            "initial value": "wire clk = en;",
            "enum": "enum logic {clk, other} e;",
            "block": "if (1) begin : clk end",
            "import": "import p::*;",
            "unknown macro": "`DECLARE",
            "defined here": "`define D logic clk;\n`D",
            "directive in a comment": "// `ifdef\nlogic clk;",
        }
        for name, item in hidden.items():
            with self.subTest(name):
                self.assertEqual(self.check(f"if (1) begin : g {item}\n{self.COVER} end", label="g.cp"),
                                 (False, "CLOCK_NOT_SUPPORTED"))
        for name, define in {"macro": "`define D logic clk;\n", "pasted": "`define lk\n`define D logic c``lk;\n",
                             "two steps": "`define E logic clk;\n`define D `E\n"}.items():
            with self.subTest(name):
                self.assertEqual(self.check(f"if (1) begin : g `D\n{self.COVER} end", define, label="g.cp"),
                                 (False, "CLOCK_NOT_SUPPORTED"))
        with self.subTest("around"):
            # Declared in the outer block, used in the inner one.
            self.assertEqual(self.check(f"if (1) begin : g logic clk; if (1) begin : h {self.COVER} end end",
                                        label="g.h.cp"), (False, "CLOCK_NOT_SUPPORTED"))
        with self.subTest("genvar"):
            self.assertEqual(self.check(f"for (genvar clk = 0; clk < 2; clk++) begin : g {self.COVER} end"),
                             (False, "CLOCK_NOT_SUPPORTED"))

    def test_other_module(self) -> None:
        sub = f"module sub (input logic clk, input logic en);\n{self.COVER}\nendmodule\n"
        loop = "for (genvar k = 0; k < 2; k++) begin : g " + self.COVER + " end"
        self.assertEqual(self.check("sub u (.clk(en), .en);", before=sub, label="u.cp"), (False, "SCOPE_NOT_SUPPORTED"))
        self.assertEqual(self.check("sub u (.clk(en), .en);", after=sub, label="u.cp"), (False, "SCOPE_NOT_SUPPORTED"))
        # A cover directly in the module cannot have a path; a top inside the DUT gives its text two places.
        self.assertEqual(self.check(self.COVER), (False, "SCOPE_NOT_SUPPORTED"))
        self.assertEqual(self.check(loop + " if (0) dut inner (.clk(en), .en);"), (False, "SCOPE_NOT_SUPPORTED"))
        self.assertEqual(self.check(loop, after="module sub; dut inner (); endmodule\n"), (False, "SCOPE_NOT_SUPPORTED"))
        self.assertEqual(self.check(loop + " class c; endclass"), (False, "SCOPE_NOT_SUPPORTED"))

    def test_condition(self) -> None:
        # The rules of a plain cover stay: the label of the text, the form, the clock and one sample.
        loop = "for (genvar k = 0; k < 2; k++) begin : g {} end"
        self.assertEqual(self.check(loop.format(self.COVER), label="g[0].cq"), (False, "COVER_NOT_SINGLE_SAMPLE"))
        self.assertEqual(self.check(loop.format("cp: cover property (@(posedge clk) en ##1 en);")),
                         (False, "COVER_NOT_SINGLE_SAMPLE"))
        self.assertEqual(self.check(loop.format("cp: cover property (@(posedge en) en);")),
                         (False, "CLOCK_NOT_SUPPORTED"))


class Reports(ProofCase):
    """Covers in generate blocks and lower instances beside the example's two targets."""

    backends = ("informal", "native")

    def setUp(self) -> None:
        super().setUp()
        self.set_formal(depth=3)
        self.cover("counts[2].cp", "counts[3].cp", "u.cs")

    def cover(self, *labels: str, successes: int = 0) -> None:
        """More covers in the coverage of the simulation, all at one position."""
        rows = [{"kind": "cover-property", "name": f"tb.dut.{label}", "source": [0, 14, 5], "attempts": 4,
                 "successes": successes, "vacuous": 0} for label in labels]
        self.tree.edit("runs/example/idle.json", lambda doc: doc["directives"].extend(rows))

    def report(self, *labels: str, shell: tuple[str, ...] | None = None, **changes: Any) -> None:
        for scenario, status in ((self.fork_scenario, "INCONCLUSIVE"), (self.native_scenario, "NOT_REACHED")):
            scenario(extra_properties=[{"id": label, "kind": "cover", "status": status} for label in labels])
        self.shell_scenario(covers=list(labels if shell is None else shell), **changes)

    def test_other_points_keep_their_answers(self) -> None:
        self.report("counts[2].cp", "counts[3].cp", "u.cs")
        docs = self.assert_proved(self.analyze(), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED, "state_11": CHECKED})
        self.assertEqual(docs["report"]["unselected_by_kind"]["directives"]["cover-property"], 3)
        self.assertIn("counts[3].cp", docs["report"]["analysis"]["proof"]["run"]["properties"])

    def test_every_cover_must_be_there(self) -> None:
        full = ("counts[2].cp", "counts[3].cp", "u.cs")
        for name, labels in {"missing": full[1:], "lower": full[:2], "other": (*full[:2], "u.ct"),
                             "extra": (*full, "counts[4].cp")}.items():
            with self.subTest(name):
                self.report(*labels)
                docs = self.assert_analyzed(self.analyze(out=name), 3, name)
                self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "PROPERTY_INVENTORY_MISMATCH")})
                # Only the shell differs: no proof, and the search keeps its answers.
                self.report(*full, shell=labels)
                docs = self.assert_analyzed(self.analyze(out=name + "-shell"), 3, name + "-shell")
                self.assertEqual(self.verdicts(docs), {"state_10": REACHED,
                                                       "state_11": ("ERROR", "PROPERTY_INVENTORY_MISMATCH")})

    def test_malformed_names(self) -> None:
        for i, label in enumerate(("counts[2]cp", "counts[02].cp", "counts[2].cp[0]", "../cp", "counts[2]..cp")):
            with self.subTest(label):
                self.report("counts[2].cp", "counts[3].cp", "u.cs", label)
                docs = self.assert_analyzed(self.analyze(out=f"name-{i}"), 3, f"name-{i}")
                self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})

    def test_covers_of_a_testbench_bind(self) -> None:
        # The testbench binds an observer into the DUT: its covers are in the coverage, never in the DUT alone.
        port = {"index": 0, "kind": "data", "name": "clk", "direction": "input", "size": 1,
                "type": {"text": "logic", "size": 1, "signed": False, "fourState": True, "packed": [], "unpacked": []}}
        sub = {"path": "u", "definition": "sub", "location": {"file": "fsm.sv", "line": 1}}
        self.sim_scenario(inspect_children={"dut": [sub], "simulation": [
            sub, {"path": "chk", "definition": "chk", "location": {"file": "tb.sv", "line": 1}, "bind": "direct",
                  "ports": [port]}]})
        self.cover("chk.cb", "chk.g[0].cb", successes=1)
        self.cover("chk2.cp")  # A block of the DUT with a longer name.
        self.report("counts[2].cp", "counts[3].cp", "u.cs", "chk2.cp")
        docs = self.assert_proved(self.analyze(), 0)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED, "state_11": CHECKED})
        # Such a cover cannot show that the assumptions leave the DUT enough freedom.
        self.set_formal(required=["chk.cb"])
        self.assert_rejected(self.analyze(out="required"), 2, "formal.required", "chk.cb", out="required")

    def test_hit_against_the_proof(self) -> None:
        # A cover that the simulation hit is checked wherever it is.
        self.cover("counts[4].cp", successes=1)
        labels = ("counts[2].cp", "counts[3].cp", "u.cs", "counts[4].cp")
        self.report(*labels, statuses={"counts[4].cp": "unreachable"})
        docs = self.assert_proved(self.analyze(), 3)
        self.assertEqual([(f["kind"], f["id"]) for f in docs["report"]["analysis"]["findings"]],
                         [("disagreement", "counts[4].cp")])
        self.assertEqual(docs["review"]["candidates"], [])

    def test_target_in_a_lower_instance(self) -> None:
        # The text at the cover's place is a plain cover of the top module, but its path says otherwise.
        def move(doc: dict) -> None:
            row = next(d for d in doc["directives"] if d["name"] == "tb.dut.cp_11")
            row["name"] = "tb.dut.u.cp_11"
        self.tree.edit("runs/example/idle.json", move)
        self.tree.edit(PLAN, lambda doc: doc["targets"][1].update(name="tb.dut.u.cp_11", label="u.cp_11"))
        run = self.scan()
        self.assertEqual(run.code, 0, run.stderr)
        docs = self.documents("scan")
        self.assertEqual({p["id"]: (p["label"], p["scan"]) for p in docs["points"]["points"]}["state_11"],
                         ("u.cp_11", "MISS"))
        change = {"cp_11": {"id": "u.cp_11"}}
        extra = [{"id": label, "kind": "cover", "status": "NOT_REACHED"}
                 for label in ("counts[2].cp", "counts[3].cp", "u.cs")]
        self.native_scenario(property_patch=change, extra_properties=extra)
        self.set_formal(backends=["native"])
        self.tree.edit(PLAN, lambda doc: doc.pop("proof"))
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": REACHED, "state_11": ("UNSUPPORTED", "SCOPE_NOT_SUPPORTED")})

    def test_plan_names(self) -> None:
        for field in ("assumptions", "required"):
            for bad in ("counts[2]", "counts[k].a", "a b"):
                with self.subTest(field=field, bad=bad):
                    self.set_formal(**{field: [bad]})
                    self.assert_rejected(self.analyze(), 2, f"formal.{field}[0]", out="analyze")
            self.set_formal(**{field: []})
        self.tree.edit(PLAN, lambda doc: doc["targets"][1].update(name="tb.dut.counts[2]", label="counts[2]"))
        self.assert_rejected(self.analyze(), 2, "targets[1].label", out="analyze")
        self.tree.edit(PLAN, lambda doc: doc["targets"][1].update(name="tb.dut.counts[3].cp", label="counts[2].cp"))
        self.assert_rejected(self.analyze(), 2, "targets[1].name", out="analyze")


@unittest.skipUnless(all(TOOLS.values()), "未実施: KIRIMASIM、FORK、NATIVE、PROOF_TOOLS を指定すると、generate の中の "
                                          "cover を実際のツールで確かめます")
class Real(ScanCase):
    fixtures = False
    PLACES = {"cp_one": [1, 11, 3], "counts[2].cp": [1, 13, 5], "counts[3].cp": [1, 13, 5], "extra.cp": [1, 18, 5]}
    IDS = {"cp_one": "one", "counts[2].cp": "two", "counts[3].cp": "three", "extra.cp": "extra"}

    def setUp(self) -> None:
        super().setUp()
        self.directory = self.tree.root / "generate"
        shutil.copytree(REPO / "tests" / "fixtures" / "generate", self.directory)

    def analyze(self, name: str, *plusargs: str, **formal: Any) -> tuple[int, dict, dict]:
        process = subprocess.run([TOOLS["KIRIMASIM"], "--top=tb", "dut.sv", "tb.sv", *plusargs,
                                  f"--coverage={name}.json", f"--result={name}-result.json"], cwd=self.directory,
                                 capture_output=True, text=True, timeout=120)
        self.assertEqual(process.returncode, 0, process.stderr)
        rows = json.loads((self.directory / f"{name}.json").read_text(encoding="utf-8"))["directives"]
        self.assertEqual({r["name"]: r["source"][1:] for r in rows},
                         {f"tb.dut.{label}": place[1:] for label, place in self.PLACES.items()})
        roles = {"as_reset": "reset", "counts[2].as_hold": "environment", "counts[3].as_hold": "environment"}
        self.tree.write("generate/plan.json", {
            "schema": "kirimasim-unr.plan/1",
            "simulation": {"result": f"{name}-result.json", "coverage": f"{name}.json", "top": "tb",
                           "instance": "tb.dut", "sources": ["dut.sv", "tb.sv"]},
            "formal": {"top": "dut", "source": "dut.sv", "clock": "clk", "edge": "posedge",
                       "initial": "declared_or_free",
                       "inputs": [{"name": n, "width": 1} for n in ("rst_n", "step", "hold")],
                       "assumptions": list(roles), "assumption_roles": roles, "required": ["counts[2].cp"],
                       "depth": 6, "backends": ["native"], "timeout_s": 60, **formal},
            "proof": {"routes": ["certificate"], "timeout_s": 20},
            "targets": [{"id": self.IDS[label], "kind": "cover-property", "name": f"tb.dut.{label}", "source": place,
                         "label": label} for label, place in self.PLACES.items()]})
        run = self.run_unr("analyze", "generate/plan.json", "--out", f"out/{name}", "--informal", TOOLS["FORK"],
                           "--native", TOOLS["NATIVE"], "--kirimasim", TOOLS["KIRIMASIM"],
                           "--proof-tools", TOOLS["PROOF_TOOLS"], "--rerun-baseline")
        self.assertTrue((self.out(name) / "manifest.json").is_file(), run.stderr)
        docs = self.documents(name)
        return run.code, docs["report"], docs["review"]

    def test_targets(self) -> None:
        code, report, review = self.analyze("idle")
        rows = {r["id"]: r for r in report["results"]}
        self.assertEqual({i: (r["verdict"], r["reason"]) for i, r in rows.items()},
                         {"one": REACHED, "two": REACHED, "three": CHECKED, "extra": CHECKED})
        self.assertEqual(code, 0)
        # n is 1 at sample 2 and 2 at sample 3 at the earliest: the reset is at sample 0.
        self.assertEqual([rows[i]["backends"]["native"]["sample"] for i in ("one", "two")], [2, 3])
        self.assertEqual({c["id"]: c["exclude_draft"]["point"] for c in review["candidates"]},
                         {"three": "tb.dut.counts[3].cp", "extra": "tb.dut.extra.cp"})
        proof = report["analysis"]["proof"]["run"]
        self.assertEqual({label: (p["status"], p["check"]) for label, p in proof["properties"].items()},
                         {"cp_one": ("covered", "VALID"), "counts[2].cp": ("covered", "VALID"),
                          "counts[3].cp": ("unreachable", "VALID"), "extra.cp": ("unreachable", "VALID")})
        # The assumptions of the loop are disabled one at a time, by path.
        each = rows["three"]["proof"]["without_each"]["runs"]
        self.assertEqual({a: (r["disabled_assumptions"], r["status"]) for a, r in each.items()},
                         {a: ([a], "unreachable") for a in ("counts[2].as_hold", "counts[3].as_hold")})

    def test_hit_turn_of_the_loop(self) -> None:
        # The turns share their position: the driven run hits one of them, and only the other is a candidate.
        code, report, review = self.analyze("drive", "+drive")
        self.assertEqual({r["id"]: (r["scan"], r["verdict"]) for r in report["results"]},
                         {"one": ("HIT", "NOT_RUN"), "two": ("HIT", "NOT_RUN"), "three": ("MISS", "UNREACHABLE"),
                          "extra": ("MISS", "UNREACHABLE")})
        self.assertEqual((code, sorted(c["id"] for c in review["candidates"])), (0, ["extra", "three"]))

    def test_assumptions_must_be_planned(self) -> None:
        roles = {"as_reset": "reset", "counts[2].as_hold": "environment"}
        code, report, _ = self.analyze("partial", assumptions=list(roles), assumption_roles=roles)
        self.assertEqual({(r["verdict"], r["reason"]) for r in report["results"]}, {("ERROR", "ASSUMPTIONS_MISMATCH")})
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
