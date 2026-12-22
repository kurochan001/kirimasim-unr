"""P12 M4 and M5 reader tests on synthetic rows. docs/example-u4 has counts to compare with kirimasim 0.7.1."""

from test_u3 import CodeCase, IDLE, IDLE_RESULT, PLAN, code_target

EXPR = ("true@0", "false@0", "true-masked@0", "false-masked@0", "unknown@0", "skipped@10")
FSM = ("state@0", "state@10", "state@other", "state@unknown", "arc@0-10", "arc@10-0", "arc@other")


class Extended(CodeCase):
    def add(self, kind, arms, unmeasured=()):
        def change(doc):
            code = doc["code"]
            code["kinds"].append(kind)
            code["definitions"] = "code-4" if kind == "fsm" else "code-3"
            for ordinal, arm in enumerate(arms):
                code["points"].append(dict(kind=kind, instance="tb.dut", source=[0, 20, 2],
                                           ordinal=ordinal, arm=arm, count=ordinal % 2))
            for i, (reason, arm) in enumerate(unmeasured):
                instance = "" if reason == "no-instance" else "tb.dut"
                code["unmeasured"].append(dict(kind=kind, instance=instance, source=[0, 30+i, 2],
                                               ordinal=0, arm=arm, reason=reason))
        self.tree.edit(IDLE, change)
        self.tree.edit(IDLE_RESULT, lambda d: d["args"].__setitem__(2, d["args"][2] + "," + kind))

    def select(self, kind, arms):
        for i, arm in enumerate(arms):
            self.add_target(code_target(f"{kind}_{i}", kind, [0, 20, 2], i, arm))

    def test_different_outcomes_and_unmeasured_terms(self):
        self.add("expression", EXPR, [("constant", "12"), ("constant-folded", ""),
                                      ("timing-control", ""), ("no-instance", "")])
        self.select("expression", EXPR)
        self.add_target(code_target("constant_term", "expression", [0, 30, 2], 0, "12"))
        self.add_target(code_target("wait", "expression", [0, 32, 2], 0, ""))
        run = self.scan(plan=PLAN)
        self.assertEqual(run.code, 4, run.stderr)
        rows = self.rows()
        for i, arm in enumerate(EXPR):
            row = rows[f"expression_{i}"]
            self.assertEqual((row["arm"], row["scan"]), (arm, "HIT" if i % 2 else "MISS"))
        for target in ("constant_term", "wait"):
            self.assertEqual(self.classes()[target], ("UNSUPPORTED", "UNMEASURED"))
        other = self.documents()["report"]["unselected_by_kind"]
        self.assertEqual(other["code"]["expression"], 0)
        self.assertEqual(other["code_unmeasured"]["expression"], 2)

    def test_mixed_versions_and_arms(self):
        self.add("expression", EXPR)
        self.add("fsm", FSM, [(r, "") for r in ("array", "partial", "mixed", "computed", "no-self",
                                              "one-value", "no-storage", "no-instance")])
        self.select("fsm", FSM)
        run = self.scan(plan=PLAN)
        self.assertEqual(run.code, 0, run.stderr)
        other = self.documents()["report"]["unselected_by_kind"]
        self.assertEqual(other["code"]["expression"], len(EXPR))
        self.assertEqual(other["code_unmeasured"]["fsm"], 8)
        self.assertEqual(self.classes()["fsm_4"], ("MISS", None))
        self.assertEqual(self.classes()["fsm_5"], ("HIT", None))
        self.tree.edit(PLAN, lambda d: d["targets"][-2].update(arm="arc@0-10"))
        self.assertEqual(self.scan(plan=PLAN, out="swap").code, 2)
        self.assertEqual(self.classes("swap")["fsm_5"], ("MAPPING_ERROR", "ARM_MISMATCH"))

    def test_no_formal_target_even_with_a_table(self):
        self.add("expression", EXPR)
        self.add("fsm", FSM)
        self.tree.edit(PLAN, lambda d: d.update(targets=[], code_targets="plan.json"))
        self.select("expression", EXPR[:2])
        self.select("fsm", FSM[:2])
        run = self.run_unr("analyze", PLAN, "--out", "out/analyze")
        self.assertEqual(run.code, 4, run.stderr)
        doc = self.documents("analyze")
        self.assertEqual(doc["report"]["analysis"]["backends"], {})
        self.assertEqual(doc["review"]["candidates"], [])
        self.assertEqual([r["reason"] for r in doc["report"]["results"]],
                         ["NO_FORMAL_TARGET", "ALREADY_HIT"] * 2)

    def test_wrong_versions(self):
        self.add("expression", EXPR)
        for version in ("code-1", "code-2", "code-4", "code-5", None):
            with self.subTest(version):
                self.tree.edit(IDLE, lambda d: d["code"].update(definitions=version))
                self.assert_rejected(self.scan(plan=PLAN), 2, "code.definitions")

    def test_wrong_outcomes(self):
        self.add("expression", ("true@0",))
        self.add("fsm", ("state@0",))
        for kind, index, arms in [
            ("expression", -2, ["", "1", "false@01", "True@2", "skipped", "true@-1", "masked@1"]),
            ("fsm", -1, ["", "arc@1-1", "arc@other-1", "arc@0-01", "state@-1", "state@01"]),
        ]:
            for arm in arms:
                with self.subTest(kind=kind, arm=arm):
                    self.tree.edit(IDLE, lambda d: d["code"]["points"][index].update(arm=arm))
                    self.assert_rejected(self.scan(plan=PLAN), 2, f"{kind} の arm")
                    self.tree.edit(IDLE, lambda d: d["code"]["points"][index].update(
                        arm="true@0" if kind == "expression" else "state@0"))
                    if arm not in ("", "1"):
                        orig = self.tree.read(PLAN)
                        self.select(kind, [arm])
                        self.assert_rejected(self.scan(plan=PLAN), 2, f"{kind} の arm")
                        self.tree.write(PLAN, orig)

    def test_reason_and_arm_must_agree(self):
        self.add("expression", (), [("constant", "0")])
        self.add("fsm", (), [("mixed", "")])
        original = self.tree.read(IDLE)
        for index, reason, arm in [(-2, "constant", ""), (-2, "constant", "01"), (-2, "constant-folded", "0"),
                                   (-2, "no-instance", ""), (-2, "bogus", ""), (-1, "mixed", "state@1"),
                                   (-1, "constant", ""), (-1, "no-instance", "")]:
            with self.subTest(index=index, reason=reason, arm=arm):
                self.tree.write(IDLE, original)
                self.tree.edit(IDLE, lambda d: d["code"]["unmeasured"][index].update(reason=reason, arm=arm))
                self.assert_rejected(self.scan(plan=PLAN), 2, "code.unmeasured")
