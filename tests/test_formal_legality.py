"""Distinguish no legal sample from just one, including a legacy raw zero."""

import os
from pathlib import Path
import tempfile
import unittest

from kirimasim_unr import backends
from support import AnalyzeCase

RAW_ZERO = dict(status="INCONSISTENT", assumption_depth_raw=0)
LEGAL = dict(status="LEGAL", vcd="work/kf_sample0.vcd")
IMPOSSIBLE = dict(status="IMPOSSIBLE")


class SampleZero(AnalyzeCase):
    def test_legal_prefix(self):
        self.set_formal(depth=2)
        for name, count, probe in (("legacy", None, None), ("unknown", None, dict(status="INCONCLUSIVE")),
                                   ("none", 0, IMPOSSIBLE), ("one", 1, LEGAL)):
            with self.subTest(name=name):
                extra = dict(legal_samples=count, sample0_check=probe) if probe else {}
                files = {LEGAL["vcd"]: "probe"} if probe == LEGAL else {}
                self.fork_scenario(report_patch=RAW_ZERO | extra, files=files)
                docs = self.assert_analyzed(self.analyze(out=name), 2, name)
                info = docs["report"]["analysis"]["backends"]["informal"]
                self.assertEqual(info["legal_samples"], count)
                self.assertEqual(info.get("sample0_check"), probe)
                self.assertEqual(info["problem"]["reason"], "LEGAL_PATHS_END")
                message = info["problem"]["message"]
                self.assertEqual("未確定" in message, count is None)
                self.assertEqual("サンプル0から" in message, count == 0)
                self.assertNotIn("サンプル -1", message)
                self.assertEqual(docs["report"]["analysis"]["findings"], [])

    def test_contradictory_prefix_or_missing_probe(self):
        self.set_formal(depth=2)
        for i, extra in enumerate((
            dict(legal_samples=1, sample0_check=LEGAL),  # no probe VCD
            dict(legal_samples=1, sample0_check=IMPOSSIBLE),
            dict(legal_samples=False, sample0_check=IMPOSSIBLE),
            dict(legal_samples=0),
            dict(sample0_check=IMPOSSIBLE),
            dict(legal_samples=None, sample0_check=IMPOSSIBLE),
            dict(status="INCONCLUSIVE", assumption_depth_raw=1, legal_samples=1),
        )):
            with self.subTest(extra=extra):
                self.fork_scenario(report_patch=RAW_ZERO | extra)
                docs = self.assert_analyzed(self.analyze(out=str(i)), 3, str(i))
                self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})

    def test_witness_at_impossible_sample_zero(self):
        self.set_formal(depth=2)
        self.fork_scenario(report_patch=dict(RAW_ZERO, legal_samples=0, sample0_check=IMPOSSIBLE),
                           property_patch={"cp_10": dict(status="COVERED", sample=0, vcd="work/fsm.cp_10.vcd")})
        docs = self.assert_analyzed(self.analyze(), 3)
        self.assertEqual(set(self.verdicts(docs).values()), {("ERROR", "REPORT_INVALID")})
        self.assertEqual(self.launches(self.sim_log), [])


@unittest.skipUnless(all(os.access(os.environ.get(k, ""), os.X_OK) for k in ("FORK", "NATIVE_VECTORS")),
                     "FORK と多ビット対応の NATIVE_VECTORS を指定")
class Counter(unittest.TestCase):
    def test_prefix_length_and_first_illegal(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "counter.sv"
            for n in range(4):
                source.write_text(f"""module cnt(input logic clk);
  logic [3:0] c = 4'd0;
  always_ff @(posedge clk) c <= c + 4'd1;
  as_count: assume property (@(posedge clk) c < 4'd{n});
  cp_zero: cover property (@(posedge clk) c == 4'd0);
endmodule
""", encoding="utf-8")
                for backend, key in ((backends.INFORMAL, "FORK"), (backends.NATIVE, "NATIVE_VECTORS")):
                    with self.subTest(n=n, backend=key):
                        out = Path(temp) / f"{n}-{key}"
                        out.mkdir()
                        run = backends.run(backend, Path(os.environ[key]), "cnt", 3, source, out, 30)
                        self.assertEqual(run.status, "INCONSISTENT" if n < 3 else "COVERED", run.problem)
                        if backend == backends.INFORMAL:
                            # The old CLI does not settle the first sample.
                            old = "legal_samples" not in run.report and n <= 1
                            self.assertEqual(run.summary()["legal_samples"], None if old else n)
                        elif n < 3:
                            self.assertEqual(run.summary()["first_illegal"], n)
                        hit = run.properties["cover", "cp_zero"]
                        self.assertEqual(hit.get("sample"), 0 if n else None)
