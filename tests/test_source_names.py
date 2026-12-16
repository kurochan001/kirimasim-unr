"""K1: names refer to independent source tables, never to command-line positions."""

from test_u3 import CodeCase, IDLE, IDLE_RESULT, PLAN

DUT = "docs/example/fsm.sv"
TB = "docs/example/tb.sv"


class Names(CodeCase):
    def table(self, *names: str) -> None:
        self.tree.edit(IDLE, lambda d: d.update(sources=names))

    def test_number_is_opaque_and_keys_do_not_include_names(self) -> None:
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        self.table(DUT, TB)
        self.tree.edit(PLAN, lambda d: [t["source"].__setitem__(0, 100) for t in d["targets"]])
        self.assertEqual(self.scan(plan=PLAN, out="names").code, 0)
        for key, row in self.rows("names").items():
            self.assertEqual(row["source_name"], DUT)
            self.assertEqual(row["warnings"], [])
            self.assertEqual(row["point_key"], self.rows()[key]["point_key"])

    def test_independent_plan_snapshot_and_reordered_measurements(self) -> None:
        self.table(DUT, TB)
        self.tree.edit(PLAN, lambda d: d["simulation"].update(source_names=[DUT, TB]))

        def swap(doc):
            doc["sources"].reverse()
            for r in doc["directives"] + doc["code"]["points"] + doc["code"]["unmeasured"]:
                r["source"][0] ^= 1
        self.tree.edit(IDLE, swap)
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        for row in self.rows().values():
            self.assertEqual(row["source"]["coverage"][0], 1)
            self.assertEqual(row["warnings"], [])

    def test_wrong_name_even_with_same_number_and_basename(self) -> None:
        self.table("other/fsm.sv", TB)
        self.assertEqual(self.scan(plan=PLAN).code, 2)
        self.assertEqual(set(self.classes().values()), {("MAPPING_ERROR", "SOURCE_MISMATCH")})

    def test_empty_names(self) -> None:
        self.table("", "")
        self.assertEqual(self.scan(plan=PLAN).code, 0)
        self.assertEqual(self.rows()["state_10"]["source_name"], "")

    def test_root(self) -> None:
        self.table("fsm.sv", "tb.sv")
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].insert(0, "--coverage-root=docs/example"))
        run = self.run_unr("scan", str(self.tree.path(PLAN)), "--out", str(self.out()), cwd=self.tree.example)
        self.assertEqual(run.code, 0, run.stderr)
        self.assertIn("--coverage-root=docs/example", self.documents()["report"]["simulation"]["options"])
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].append("--coverage-root=."))
        self.assert_rejected(self.scan(plan=PLAN, out="twice"), 2, "--coverage-root", out="twice")

    def test_names_resolve_twins_but_not_ambiguous_or_unnamed_twins(self) -> None:
        def twins(doc):
            directive = doc["directives"][0]
            doc["directives"].append(dict(directive, source=[2, 12, 3], successes=1))
            rows = doc["code"]["points"]
            rows.append(dict(next(r for r in rows if r["source"] == [0, 7, 7]), source=[2, 7, 7], count=10))
        self.tree.edit(IDLE, twins)
        for case, other, code in [("header", "include/fsm.sv", 0), ("same", DUT, 2), ("empty", "", 2)]:
            with self.subTest(case):
                self.table(DUT, TB, other)
                self.assertEqual(self.scan(plan=PLAN, out=case).code, code)
                for point in ("state_10", "hi_update"):
                    self.assertEqual(self.classes(case)[point], ("MAPPING_ERROR", "DUPLICATE_NAME")
                                     if code else ("MISS", None))

    def test_indices_checked_before_classification(self) -> None:
        self.table(DUT)
        self.assert_rejected(self.scan(plan=PLAN), 2, "code.points[0].source[0]", "sources")
        self.table(DUT, TB)
        self.tree.edit(PLAN, lambda d: d["simulation"].update(source_names=[]))
        self.assert_rejected(self.scan(plan=PLAN), 2, "targets[0].source[0]", "source_names")

    def test_malformed_tables(self) -> None:
        for table in (None, "file", [True], [0], ["/file"], ["a//b"], ["a/../b"], ["./file"], ["a\0b"]):
            with self.subTest(table):
                self.tree.edit(IDLE, lambda d: d.update(sources=table))
                self.assert_rejected(self.scan(plan=PLAN), 2, "sources")

    def test_extension_fields_but_no_duplicate_keys(self) -> None:
        def extend(doc):
            for obj in [doc, doc["directives"][0], doc["code"], doc["code"]["points"][0],
                        doc["code"]["unmeasured"][0]]:
                obj["extension"] = {"key": 1}
        self.tree.edit(IDLE, extend)
        self.assertEqual(self.scan(plan=PLAN, out="ext").code, 0)
        self.tree.edit_text(IDLE, '"extension":', '"extension": null, "extension":')
        self.assert_rejected(self.scan(plan=PLAN), 2, "重複")
