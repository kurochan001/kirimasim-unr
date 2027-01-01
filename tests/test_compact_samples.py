"""Long U5 sweeps retain every count and the raw first-hit and failure evidence."""

import gzip
from itertools import product
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import zlib

from run_bin_samples import compare, trial_count
import test_binsearch as example
import test_per_bin_hits as separate
from test_sample_lines import TB


class TrialCount(unittest.TestCase):
    def test_all_lengths_and_word_widths(self):
        for width, depth, states in product(range(1, 6), range(5), (False, True)):
            expected = sum((4 if states else 2) ** (width * n) for n in range(depth + 1))
            self.assertEqual(trial_count(width, depth, states, expected), expected)
            with self.assertRaises(ValueError):
                trial_count(width, depth, states, expected - 1)
        self.assertEqual(trial_count(2, 4, True, 69905), 69905)

    def test_large_exponent_rejected_before_enumeration(self):
        with self.assertRaisesRegex(ValueError, "1,024"):
            trial_count(64, 10**9, True, 1024)


@unittest.skipUnless(os.access(example.SIM, os.X_OK), "本体が必要です")
class CompactSweep(example.Measured):
    setup_guards = separate.PerBinHits.setup_guards
    sweep = example.SampleChecks.sweep

    def read_rows(self, folder):
        report = self.tree.read(folder + "/summary.json")
        path = self.tree.path(folder) / report["compact"]["measurements"]
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream]
        self.assertEqual(len(rows), report["trials"])
        saved = {r["directory"] for r in rows if "directory" in r}
        self.assertEqual(saved, {p.name for p in path.parent.glob("trial-*")})
        for name in saved:
            self.assertTrue((path.parent / name / "wave.vcd").is_file())
        return report, rows

    def test_limit_before_output_and_existing_files_untouched(self):
        self.measure("+once")
        for limit in ("0", "-1", "20"):
            run = self.sweep("limited", "--four-state", "--depth", "2", "--compact", limit)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertFalse(self.tree.path("limited").exists())
        run = self.sweep("limited", "--four-state", "--depth", "2", "--compact", "21")
        self.assertEqual(run.returncode, 0, run.stderr)
        report, rows = self.read_rows("limited")
        self.assertEqual(report["compact"]["planned"], 21)
        self.assertEqual([r["stimulus"][:r["edges"]] for r in rows],
                         ["".join(w) for d in range(3) for w in product("01xz", repeat=d)])
        self.assertEqual(self.sweep("limited", "--depth", "0", "--compact", "1").returncode, 2)
        self.assertEqual(self.read_rows("limited"), (report, rows))

    def test_progress_follows_the_compressed_prefix(self):
        self.measure("+once")
        folder = self.tree.path("stream")
        observed = []

        def progress(message, **kwargs):
            # Read before the writer closes the gzip stream.
            data = (folder / "measurements.jsonl.gz").read_bytes()
            rows = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(data).splitlines()
            observed.append((message, [json.loads(r)["edges"] for r in rows]))

        with patch("run_bin_samples.print", side_effect=progress):
            report = compare(str(self.tree.path(example.PLAN)), folder, Path(example.SIM).resolve(), 1, True, compact=5)
        self.assertEqual(report["trials"], 5)
        self.assertEqual(observed, [("1/5 通りを照合しました", [0])])

    def test_per_bin_first_thresholds_and_site_counts(self):
        self.setup_guards("!q", keys=separate.KEYS)
        args = ("--per-bin-hits", "--depth", "4")
        for folder, extra in (("all", ()), ("small", ("--compact", "31"))):
            run = self.sweep(folder, *args, *extra)
            self.assertEqual(run.returncode, 0, run.stderr)
        original = self.tree.read("all/summary.json")
        report, rows = self.read_rows("small")
        for field in ("first", "trials", "sample_lines", "hits_per_match_by_bin"):
            self.assertEqual(report[field], original[field])
        self.assertEqual(len(list(self.tree.path("all").glob("trial-*"))), 31)
        self.assertEqual({r["directory"] for r in rows if "directory" in r},
                         {r["directory"] for r in original["first"].values()})
        for r in rows:
            ones = r["stimulus"][:r["edges"]].count("1")
            self.assertEqual(r["hits"], {"gated_low": 2 * ((ones + 1) // 2), "gated_high": ones // 2})
            self.assertEqual(r["sample_lines"]["counts"]["call_0"], ones)

    def test_shortest_mismatch_retains_measurement_and_prediction(self):
        self.measure("+edges=0")
        self.tree.edit(example.PLAN, lambda doc: doc["bin_search"]["conditions"]["gated_low"].update(state=1))
        run = self.sweep("bad", "--compact", "31")
        self.assertEqual(run.returncode, 1, run.stderr)
        report, rows = self.read_rows("bad")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1], report["failure"])
        self.assertEqual(rows[-1]["reason"], "COUNT_MISMATCH")

    def test_failed_stimulus_preserves_the_last_trial(self):
        self.tree.edit_text(TB, "en = stimulus[3-i];", "en = 0;")
        self.measure("+once")
        run = self.sweep("stuck", "--compact", "31")
        self.assertEqual(run.returncode, 1, run.stderr)
        report, rows = self.read_rows("stuck")
        self.assertEqual(report["failure"]["reason"], "REPLAY_MISMATCH")
        self.assertEqual(rows[-1], report["failure"])
