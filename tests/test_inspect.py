"""analyze checks the plan against kirimasim inspect (P8 M1) before any search (spec IN-01, decision D1, K2).

The fake kirimasim answers ``inspect`` from the ANSI port lists of the
sources; FAKE_KIRIMASIM changes one thing at a time.
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from support import AnalyzeCase

REACHED = {"state_10": ("REACHABLE", "WITNESS_REPLAYED"), "state_11": ("INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET")}
LOGIC = {"text": "logic", "size": 1, "signed": False, "fourState": True, "packed": [], "unpacked": []}
CLOCK = {"index": 0, "kind": "data", "name": "clk", "direction": "input", "size": 1, "type": LOGIC}
EN = {"index": 1, "kind": "data", "name": "en", "direction": "input", "size": 1, "type": LOGIC}


def parameter(value: str, override: str = "none", name: str = "W") -> dict[str, Any]:
    return {"name": name, "kind": "value", "local": False, "override": override, "constType": "integral",
            "value": {"bin": value, "dec": str(int(value, 2))}}


class Inspect(AnalyzeCase):
    def setUp(self) -> None:
        super().setUp()
        self.set_formal(depth=3)

    def queries(self) -> list[list[str]]:
        return self.launches(self.base / "kirimasim.log-inspect")

    def test_checked(self) -> None:
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), REACHED)
        record = docs["report"]["analysis"]["inspect"]
        self.assertEqual((record["status"], record["definition"], record["inputs"]),
                         ("CHECKED", "fsm", [{"name": "en", "width": 1}]))
        self.assertEqual(record["parameters"], {"names": [], "overridden": [], "differences": []})
        # The simulated instance with the run's own arguments, and the DUT alone from formal.source.
        self.assertEqual(record["queries"]["simulation"]["argv"],
                         ["kirimasim", "inspect", "--top=tb", "docs/example/fsm.sv", "docs/example/tb.sv",
                          "--instance=tb.dut", "--depth=all", "--format=json"])
        self.assertEqual(record["queries"]["dut"]["argv"],
                         ["kirimasim", "inspect", "--top=fsm", "fsm.sv", "--instance=fsm", "--depth=all",
                          "--format=json"])
        self.assertEqual(record["hierarchy"], {"instances": [""], "bound": [], "differences": []})
        evidence = self.out() / record["evidence"]
        self.assertEqual(json.loads((evidence / "simulation.json").read_text(encoding="utf-8"))["schema"],
                         "kirimasim.introspect/1")
        self.assertTrue((evidence / "dut.json").is_file())
        self.assertEqual(len(self.queries()), 2)

    def test_unavailable(self) -> None:
        # A kirimasim before P8 M1: nothing is checked and nothing changes.
        self.sim_scenario(inspect_exit=2)
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), REACHED)
        record = docs["report"]["analysis"]["inspect"]
        self.assertEqual(record["status"], "UNAVAILABLE")
        self.assertIn("終了値 2", record["message"])

    def test_no_query_without_a_search(self) -> None:
        self.tree.use_mode("drive")
        self.tree.edit("docs/example/plan.json", lambda doc: doc["targets"].pop())
        docs = self.assert_analyzed(self.analyze(), 0)
        self.assertNotIn("inspect", docs["report"]["analysis"])
        self.assertEqual(self.queries(), [])

    def test_plan_errors(self) -> None:
        cases = [
            ("another definition", {"inspect_definition": "other"}, "formal.top"),
            ("another file", {"inspect_file": "docs/example/tb.sv"}, "formal.source"),
            ("no clock", {"inspect_ports": [EN]}, "formal.clock"),
            ("a wide clock", {"inspect_ports": [dict(CLOCK, size=2), EN]}, "formal.clock"),
            ("declared without override", {"inspect_parameters": {"simulation": [parameter("10")],
                                                                  "dut": [parameter("01")]}},
             "formal.parameter_overrides"),
        ]
        for name, scenario, needle in cases:
            with self.subTest(name):
                if name == "declared without override":
                    self.set_formal(parameter_overrides={})
                self.sim_scenario(**scenario)
                self.assert_rejected(self.analyze(out=name), 2, needle, "kirimasim inspect", out=name)
        self.assertEqual(self.launches(self.fork_log), [])

    def test_ports_unr_cannot_drive(self) -> None:
        self.sim_scenario(inspect_ports=[CLOCK, EN, {"index": 2, "kind": "data", "name": "bus",
                                                     "direction": "inout", "size": 1}])
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs), {"state_10": ("UNSUPPORTED", "PORT_NOT_SUPPORTED"),
                                               "state_11": ("UNSUPPORTED", "PORT_NOT_SUPPORTED")})
        self.assertIn("bus", docs["report"]["results"][0]["message"])
        self.assertEqual(self.launches(self.fork_log), [])

    def test_ports_without_a_name_or_a_bit_size(self) -> None:
        # An unnamed port, a string and an unpacked array: no crash, the points are UNSUPPORTED.
        for name, port, needle in (
                ("unnamed", {"index": 2, "kind": "data", "direction": "input", "size": 1, "type": LOGIC}, "#2"),
                ("string", {"index": 2, "kind": "data", "name": "s", "direction": "input", "size": None,
                            "vector": None, "type": {"text": "string", "packed": [], "unpacked": []}}, "s（string）"),
                ("real", {"index": 2, "kind": "data", "name": "r", "direction": "input", "size": 64,
                          "type": {"text": "real", "size": 64, "packed": [], "unpacked": []}}, "r（real）"),
                ("unpacked", {"index": 2, "kind": "data", "name": "u", "direction": "input", "size": 2,
                              "type": dict(LOGIC, text="logic$[0:1]", size=2,
                                           unpacked=[{"left": 0, "right": 1}])}, "u（logic$[0:1]）")):
            with self.subTest(name):
                self.sim_scenario(inspect_ports=[CLOCK, EN, port])
                docs = self.assert_analyzed(self.analyze(out=name), 4, name)
                self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "PORT_NOT_SUPPORTED"))
                self.assertIn(needle, docs["report"]["results"][0]["message"])
        # A planned input UNR cannot drive is PORT_NOT_SUPPORTED, not a formal.inputs mismatch.
        self.sim_scenario(inspect_ports=[CLOCK, dict(EN, type={"text": "real", "size": 1, "packed": [],
                                                              "unpacked": []})])
        docs = self.assert_analyzed(self.analyze(out="planned-real"), 4, "planned-real")
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "PORT_NOT_SUPPORTED"))

    def test_parameters_inside_the_dut(self) -> None:
        # A testbench defparam reaches tb.dut.u: the DUT alone keeps INV=0, so the models differ.
        inner = [{"path": "u", "definition": "sub", "location": {"file": "fsm.sv", "line": 1}}]
        self.sim_scenario(inspect_children={
            "simulation": [dict(inner[0], parameters=[parameter("1", "defparam", name="INV")])],
            "dut": [dict(inner[0], parameters=[parameter("0", name="INV")])]})
        docs = self.assert_analyzed(self.analyze(out="defparam"), 4, "defparam")
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "PARAMETERS_OVERRIDDEN"))
        record = docs["report"]["analysis"]["inspect"]
        self.assertEqual(record["parameters"]["differences"], ["u.INV"])
        self.assertEqual(record["parameters"]["overridden"], ["u.INV"])
        self.assertEqual(record["hierarchy"]["instances"], ["", "u"])
        # The same value inside: confirmed.
        self.sim_scenario(inspect_children={"simulation": [dict(inner[0], parameters=[parameter("0", name="INV")])],
                                            "dut": [dict(inner[0], parameters=[parameter("0", name="INV")])]})
        record = self.assert_analyzed(self.analyze(out="same"), 4, "same")["report"]["analysis"]["inspect"]
        self.assertEqual((record["parameters"]["differences"], record["hierarchy"]["differences"]), ([], []))

    def test_hierarchy(self) -> None:
        sub = {"path": "u", "definition": "sub", "location": {"file": "fsm.sv", "line": 1}}
        observer = {"path": "c", "definition": "chk", "location": {"file": "tb.sv", "line": 1}, "bind": "direct",
                    "ports": [CLOCK]}
        cases = (
            ("observing bind", {"simulation": [sub, observer, dict(sub, path="c.v")], "dut": [sub]}, None),
            ("driving bind", {"simulation": [sub, dict(observer, ports=[CLOCK, dict(EN, direction="output")])],
                              "dut": [sub]}, "c は入力以外のポートを持つ bind"),
            ("extra instance", {"simulation": [sub, dict(sub, path="w")], "dut": [sub]}, "w は DUT 単独にない"),
            ("missing instance", {"simulation": [], "dut": [sub]}, "u はシミュレーションにない"),
            ("other definition", {"simulation": [dict(sub, definition="sub2")], "dut": [sub]}, "u の定義が sub2"),
        )
        for name, children, needle in cases:
            with self.subTest(name):
                launched = len(self.launches(self.fork_log))
                self.sim_scenario(inspect_children=children)
                docs = self.assert_analyzed(self.analyze(out=name.replace(" ", "-")), 4, name.replace(" ", "-"))
                record = docs["report"]["analysis"]["inspect"]
                if needle is None:
                    self.assertEqual(record["hierarchy"]["bound"], ["c"])
                    self.assertEqual(record["hierarchy"]["differences"], [])
                    self.assertNotEqual(self.verdicts(docs)["state_10"][0], "UNSUPPORTED")
                else:
                    self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "HIERARCHY_DIFFERS"))
                    self.assertIn(needle, docs["report"]["results"][0]["message"])
                    self.assertEqual(len(self.launches(self.fork_log)), launched)

    def test_overridden_parameters(self) -> None:
        # Not declared: the search and the replay would see another model, so the points are UNSUPPORTED.
        self.sim_scenario(inspect_parameters={"simulation": [parameter("10", "assignment")],
                                              "dut": [parameter("01")]})
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "PARAMETERS_OVERRIDDEN"))
        self.assertEqual(docs["report"]["analysis"]["inspect"]["parameters"]["differences"], ["W"])
        self.assertEqual(self.launches(self.fork_log), [])

    def test_string_parameters_with_the_same_text(self) -> None:
        # "\xff" and "\xc3\xbf" both read as U+00FF; only the first is not UTF-8 and has valueHex (0.7.0).
        text = {"name": "S", "kind": "value", "local": False, "constType": "string", "value": "\u00ff"}
        utf8, byte = dict(text, override="assignment"), dict(text, override="none", valueHex="ff")
        self.sim_scenario(inspect_parameters={"simulation": [utf8], "dut": [byte]})
        docs = self.assert_analyzed(self.analyze(out="bytes"), 4, "bytes")
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "PARAMETERS_OVERRIDDEN"))
        self.assertEqual(docs["report"]["analysis"]["inspect"]["parameters"]["differences"], ["S"])
        self.sim_scenario(inspect_parameters={"simulation": [dict(byte, override="assignment")], "dut": [byte]})
        docs = self.assert_analyzed(self.analyze(out="same"), 4, "same")
        self.assertEqual(docs["report"]["analysis"]["inspect"]["parameters"]["differences"], [])


if __name__ == "__main__":
    unittest.main()
