"""Check the boundary between ordered source sets and single-source UNR plans."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from kirimasim_unr import targets
from kirimasim_unr.errors import InputError
from support import sha256_file

GENERATOR = os.environ.get("UNR_TARGETS", "")


class SourceIdentity(unittest.TestCase):
    def test_never_accept_multiple_files_as_a_single_source(self):
        # Even a copy carrying a single digest and otherwise valid rows must fail.
        doc = {"schema": "kirimasim-unr.targets/2", "top": "t", "clock": "clk",
               "generator": {"name": "unr-targets", "version": "0.5/multi-file/top-only/test"},
               "definitions": "code-1", "source_sha256": "0" * 64,
               "targets": [dict(id="r", kind="line", instance="", line=5, column=1, ordinal=0,
                                arm="", condition="1'b1")]}
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "table.json"
            path.write_text(json.dumps(doc))
            with self.assertRaisesRegex(InputError, "targets/2.*formal.source"):
                targets.load(path, "table.json")

    @unittest.skipUnless(os.access(GENERATOR, os.X_OK), "未実施: 本体の生成器が必要です")
    def test_regeneration_requires_the_same_files_and_compilation(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            logic = root / "logic.sv"
            logic.write_text("module enabled(input logic x, output logic ok); assign ok = x; endmodule\n")
            (root / "top.sv").write_text("module event_log(input logic clk, ack);\n"
                                         "  wire valid; logic seen = 0; enabled e(ack, valid);\n"
                                         "  always_ff @(posedge clk) if (valid) seen <= 1;\nendmodule\n")
            files = [logic.name, "top.sv"]

            def generate(names, *options):
                return subprocess.run([GENERATOR, "--top-only", *options, "event_log", "clk", *names],
                                      cwd=root, capture_output=True, timeout=30)

            run = generate(files)
            if run.returncode == 2 and b"usage:" in run.stderr and b"--single-unit" not in run.stderr:
                self.skipTest("未実施: 複数ファイルに対応した生成器が必要です")
            self.assertEqual(run.returncode, 0, run.stderr)
            table = root / "table.json"
            table.write_bytes(run.stdout)
            doc = json.loads(run.stdout)
            self.assertEqual(doc["sources"], [dict(path=f, sha256=sha256_file(root / f)) for f in files])
            self.assertEqual({r["source_index"] for r in doc["targets"]}, {1})
            with self.assertRaisesRegex(InputError, "targets/2"):
                targets.load(table, table.name)
            verify = "--check-table=table.json"
            self.assertEqual(generate(files, verify).returncode, 0)
            self.assertEqual(generate(files[::-1], verify).returncode, 2)
            self.assertEqual(generate(files, verify, "--single-unit").returncode, 2)
            logic.write_text(logic.read_text().replace("ok = x", "ok = !x"))
            self.assertEqual(json.loads(generate(files).stdout)["targets"], doc["targets"])
            stale = generate(files, verify)
            self.assertEqual((stale.returncode, stale.stdout), (2, b""))
            self.assertIn(b"differs", stale.stderr)
