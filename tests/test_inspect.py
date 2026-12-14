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
CLOCK = {"index": 0, "kind": "data", "name": "clk", "direction": "input", "size": 1}
EN = {"index": 1, "kind": "data", "name": "en", "direction": "input", "size": 1}


def parameter(value: str, override: str = "none") -> dict[str, Any]:
    return {"name": "W", "kind": "value", "local": False, "override": override, "constType": "integral",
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
                          "--instance=tb.dut", "--format=json"])
        self.assertEqual(record["queries"]["dut"]["argv"],
                         ["kirimasim", "inspect", "--top=fsm", "fsm.sv", "--instance=fsm", "--format=json"])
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

    def test_overridden_parameters(self) -> None:
        # Not declared: the search and the replay would see another model, so the points are UNSUPPORTED.
        self.sim_scenario(inspect_parameters={"simulation": [parameter("10", "assignment")],
                                              "dut": [parameter("01")]})
        docs = self.assert_analyzed(self.analyze(), 4)
        self.assertEqual(self.verdicts(docs)["state_10"], ("UNSUPPORTED", "PARAMETERS_OVERRIDDEN"))
        self.assertEqual(docs["report"]["analysis"]["inspect"]["parameters"]["differences"], ["W"])
        self.assertEqual(self.launches(self.fork_log), [])


if __name__ == "__main__":
    unittest.main()
