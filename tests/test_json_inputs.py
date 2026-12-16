"""Reject malformed data at the input boundary, before writing any output."""

import sys
import unittest

from kirimasim_unr.jsonutil import JsonError, load_json_strict
from support import PLAN, ScanCase


class JsonInputs(unittest.TestCase):
    def test_unicode_and_finite_numbers(self):
        doc = load_json_strict(br'{"\u65e5\u672c": ["\uD83D\uDE00", "\\ud800", 1.25e2]}')
        self.assertEqual(doc, {"日本": ["😀", "\\ud800", 125.0]})

    def test_invalid_tool_output(self):
        for data in (br'{"a":"\ud800"}', br'{"\udfff":[0]}', b'{"t":1e999}', b'[-1e999]'):
            with self.subTest(data=data), self.assertRaises(JsonError):
                load_json_strict(data)
        limit = sys.get_int_max_str_digits()
        if limit:
            with self.assertRaises(JsonError):
                load_json_strict(b"1" * (limit + 1))


class OriginalInputs(ScanCase):
    def test_malformed_result(self):
        path = self.tree.path("runs/example/idle-result.json")
        before = path.read_bytes()
        cases = [(b'"name":"kirimasim"', br'"name":"\uD800"', "サロゲート"),
                 (b'"seed":0', b'"seed":1e999', "JSON")]
        limit = sys.get_int_max_str_digits()
        if limit:
            cases.append((b'"seed":0', b'"seed":' + b"9" * (limit + 1), "JSON"))
        for old, fragment, field in cases:
            with self.subTest(field=field):
                path.write_bytes(before.replace(old, fragment))
                self.assert_rejected(self.scan(), 2, field)

    def test_reject_before_passing_args_to_a_child(self):
        path = "runs/example/idle-result.json"
        for arg, error in (("--seed=" + "9" * 5000, "--seed"), ("--coverage-root=x\0y", "NUL"), ("+x\0y", "NUL")):
            with self.subTest(error=error):
                self.tree.edit(path, lambda d: d["args"].insert(0, arg))
                self.assert_rejected(self.scan(), 2, error)
                self.tree.edit(path, lambda d: d["args"].pop(0))
        self.tree.edit(PLAN, lambda d: d["formal"].update(source="x\0y"))
        self.assert_rejected(self.scan(), 2, "formal.source", "NUL")
