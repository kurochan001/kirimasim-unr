"""PR-02. COI projection can hide inputs and uninitialized registers from the certificate model."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kirimasim_unr import certificates, procs, proof, unreachable
from kirimasim_unr.jsonutil import sha256_hex

# The two history registers occur in different properties of the same DUT.
FULL = """1 sort bitvec 1
2 input 1 m.clk
3 input 1 m.en
4 state 1 m.q
5 input 1 informal_x_0
6 state 1 informal_past_0
7 state 1 informal_past_1
8 xor 1 7 7
9 constraint 8 m.env
10 bad 6 m.assertion
11 next 1 6 3
12 next 1 7 3
13 next 1 4 5
"""
PRUNED = """1 sort bitvec 1
2 zero 1
3 bad 2 m.cp
"""


class Inventory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def model(self, text):
        path = self.root / "prop_0.btor2"
        path.write_text(text)
        return certificates.read_btor2(path)

    def test_projection_has_no_unused_port(self):
        ports = {"m.clk", "m.en"}
        self.assertTrue(self.model(PRUNED).needs_inventory(ports))
        self.assertFalse(self.model(FULL).needs_inventory(ports))
        self.assertTrue(self.model(FULL).needs_inventory(ports | {"m.ld"}))
        self.assertTrue(self.model(FULL.replace("8 xor 1 7 7", "8 xor 1 7 2")).needs_inventory(ports))

    def run_inventory(self, full, code=0, **changes):
        def lower(argv, directory, timeout, stdout, stderr, display):
            self.assertEqual(argv[1:], ["lower", "--top", "m", "--emit-svmeta", "inventory.svmeta.json", "dut.sv"])
            meta = dict(schema="svmeta/v1", top="m", model_sha256=sha256_hex(full.encode()))
            (directory / argv[5]).write_text(json.dumps({**meta, **changes}))
            stdout.write_text(full)
            stderr.write_text("")
            return procs.Execution(tuple(display), code, code is None, 0.01)
        run = proof.ProofRun(self.root, "proof/", (), True)
        prop = proof.ShellProperty("cp", "unreachable", model="prop_0.btor2", check="VALID")
        run.properties["cp"] = prop
        with patch.object(procs, "run", side_effect=lower):
            proof._inventory(run, Path("informal"), "m", ("clk", "en"), ("env",), 5)
        outcomes = {"flag": {"verdict": "UNREACHABLE", "reason": "CERTIFICATE_CHECKED", "exit_code": 0}}
        unreachable.withhold(outcomes, True, "", {}, set(), run, {"flag": "cp"}, False)
        return run, prop, outcomes["flag"]

    def test_collect_hazards_without_treating_an_assertion_as_the_cover(self):
        run, prop, flag = self.run_inventory(FULL)
        self.assertEqual(run.inventory["status"], "CHECKED")
        self.assertEqual(prop.free_inputs, ["informal_x_0"])
        self.assertEqual(prop.open_states(), ["informal_past_1", "m.q"])
        self.assertEqual(prop.unrelated, ["informal_past_0"])
        self.assertEqual(prop.widths["m.q"], 1)
        self.assertEqual({v["code"] for v in flag["withheld"]}, {"FOUR_STATE_GAP", "UNINITIALIZED_STATE"})
        self.assertFalse(flag["candidate"])
        record = unreachable.proof_record(run, "cp")
        self.assertIn("proof/inventory.btor2", unreachable.evidence_paths(record))
        self.assertIn("proof/inventory.svmeta.json", unreachable.evidence_paths(record))

    def test_model_must_match_the_whole_lowering(self):
        for change in ({"top": "another"}, {"schema": "svmeta/v0"},
                       {"model_sha256": sha256_hex((FULL + "14 input 1 informal_x_1\n").encode())}):
            with self.subTest(change=change):
                run, prop, flag = self.run_inventory(FULL, **change)
                self.assertEqual(run.inventory["status"], "UNAVAILABLE")
                self.assertEqual(prop.check, "VALID")
                self.assertFalse(flag["candidate"])

    def test_incomplete_inventory_never_permits_a_candidate(self):
        for full, code in ((FULL, 2), (FULL, None), ("", 0), (FULL.replace("m.env", "m.other"), 0),
                           (FULL.replace("m.en", "m.wrong"), 0), (FULL + "14 state 999 m.bad\n", 0)):
            with self.subTest(code=code, full=full):
                run, prop, flag = self.run_inventory(full, code)
                self.assertEqual(run.inventory["status"], "UNAVAILABLE")
                self.assertEqual(prop.check, "VALID")
                self.assertFalse(flag["candidate"])
                self.assertEqual([r["code"] for r in flag["withheld"]], ["FOUR_STATE_GAP"])
