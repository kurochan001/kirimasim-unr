"""The command line entry point and helpers outside the acceptance IDs."""

from __future__ import annotations

import unittest

from support import PLAN, ScanCase

from kirimasim_unr import __version__
from kirimasim_unr.errors import InputError
from kirimasim_unr.jsonutil import canonical, load_json


class Commands(ScanCase):
    def test_analyze_needs_the_checkers(self) -> None:
        run = self.run_unr("analyze", PLAN, "--out", "out/analyze", "--informal", "docs/example/none",
                           "--native", "docs/example/none", "--kirimasim", "docs/example/none")
        self.assertEqual(run.code, 2)
        self.assertIn("docs/example/none", run.stderr)
        self.assertFalse(self.out("analyze").exists())

    def test_usage_error_is_exit_2(self) -> None:
        run = self.run_unr("scan", PLAN)
        self.assertEqual(run.code, 2)
        self.assertIn("--out", run.stderr)

    def test_unknown_command_is_exit_2(self) -> None:
        self.assertEqual(self.run_unr("prove", PLAN, "--out", "out/x").code, 2)

    def test_version(self) -> None:
        run = self.run_unr("--version")
        self.assertEqual(run.code, 0)
        self.assertIn(__version__, run.stdout)

    def test_missing_plan_is_exit_2(self) -> None:
        run = self.run_unr("scan", "docs/example/none.json", "--out", "out/x")
        self.assertEqual(run.code, 2)
        self.assertIn("計画 docs/example/none.json: ファイルがありません", run.stderr)


class Json(unittest.TestCase):
    def test_canonical_form_sorts_keys_without_spaces(self) -> None:
        self.assertEqual(canonical({"b": [2, 1], "a": "é"}), '{"a":"é","b":[2,1]}'.encode("utf-8"))

    def test_nan_and_duplicate_keys_are_rejected(self) -> None:
        for text in (b'{"a": NaN}', b'{"a": 1, "a": 2}', b'{"a": 1', "﻿{}".encode("utf-8"), b"\xff"):
            with self.subTest(text):
                with self.assertRaises(InputError):
                    load_json(text, "test")


if __name__ == "__main__":
    unittest.main()
