"""The conservative reading of the DUT's text (kirimasim_unr/rtl.py), used by the target tables' checks.

It may refuse a design that is fine, never accept one it cannot read: these
tests pin both what it reads and where it stops (review of U4a).
"""

from __future__ import annotations

import unittest

from kirimasim_unr import rtl

DUT = """module top(input logic clk, en, output logic o);
  // logic hidden; always_comb hidden = en;
  logic [0:1] q = 2'b00;
  logic r = 1'b0, s = 1'b0;
  (* keep *) logic t;
  assign o = q[0] & r;
  always_ff @(posedge clk) begin
    if (en) q <= {q[1], 1'b1};
    else if (r) q <= 2'b00;
    case (q)
      2'b00: r <= 1'b1;
      default: r <= s;
    endcase
  end
  always_ff @(posedge clk) if (en) s <= 1'b1; else s <= 1'b0;
  always_comb t = r ? "a//b" == "x" : s;
  initial $display("endmodule");
  c_r: cover property (@(posedge clk) r && !s);
endmodule
"""


class Blank(unittest.TestCase):
    def test_comments_and_strings(self) -> None:
        text = rtl.blank(DUT)
        self.assertEqual(len(text), len(DUT))
        self.assertEqual(text.count("\n"), DUT.count("\n"))
        self.assertNotIn("hidden", text)
        self.assertNotIn("a//b", text)
        self.assertEqual(text.count("endmodule"), 1)
        self.assertIn('$display("         ")', text)
        self.assertEqual(rtl.blank('"a\\"//b" x'), '"      " x')


class Items(unittest.TestCase):
    def test_items(self) -> None:
        module = rtl.Module(DUT, "top")
        kinds = [(item.kind, item.header) for item in module.items]
        self.assertEqual(kinds, [("item", ""), ("item", ""), ("item", ""), ("assign", ""),
                                 ("always_ff", "@ ( posedge clk )"), ("always_ff", "@ ( posedge clk )"),
                                 ("always_comb", ""), ("initial", ""), ("item", "")])
        # The second always_ff takes its whole if-else statement, past the first semicolon.
        second = module.items[5]
        self.assertEqual(module.word(second.last - 1), ";")
        self.assertEqual(module.word(second.last), "always_comb")
        self.assertFalse(any(module.declares(item) for item in module.items if item.kind in rtl.PROCEDURAL))

    def test_constructs(self) -> None:
        cases = {
            "if (W > 1) begin : g logic x; end": "generate",
            "for (genvar i = 0; i < 2; i++) begin assign o = en; end": "generate",
            "generate assign o = en; endgenerate": "generate",
            "function automatic int f(int a); return a; endfunction": "function",
            "task t; endtask": "task",
            "sub u(.a(en), .b());": "item",
            "always @* begin o = en; end": "always",
            "always_latch if (en) o <= 1'b1;": "always_latch",
            "property p; @(posedge clk) en; endproperty": "property",
        }
        for text, kind in cases.items():
            with self.subTest(text):
                module = rtl.Module(f"module m(input logic clk, en, output logic o);\n{text}\nendmodule\n", "m")
                self.assertEqual([item.kind for item in module.items], [kind])

    def test_statements(self) -> None:
        text = ("module m(input logic clk);\n"
                "always_ff @(posedge clk) begin : b\n"
                "  lbl: if (a) x <= 1; else if (b) begin x <= 2; end else x <= 3;\n"
                "  unique case (s) 0: x <= 0; default: begin x <= 1; end endcase\n"
                "  for (int i = 0; i < 2; i++) y[i] <= 0;\n"
                "  assert (x) else $error(\"x\");\n"
                "end\n"
                "assign w = 1;\n"
                "endmodule\n")
        module = rtl.Module(text, "m")
        self.assertEqual([item.kind for item in module.items], ["always_ff", "assign"])

    def test_declarations_in_blocks(self) -> None:
        # Names of a block's own (logic, a user type, a packed user type, automatic) against statements.
        declaring = ("logic x;", "int x = 0;", "state_t x;", "pkg::t x;", "pair_t [1:0] x;", "automatic int x;",
                     "var x;", "x_t #(4) x;")
        statements = ("x <= 1;", "x[1] = 0;", "x.a <= 0;", "f(x);", "$display(x);", "lbl: x <= 1;",
                      "if (x) y <= 1;", "{x, y} <= 0;", "x++;", "@(posedge clk) x <= 1;", ";")
        for first in declaring + statements:
            with self.subTest(first):
                module = rtl.Module(f"module m(input logic clk);\nalways_ff @(posedge clk) begin {first} end\n"
                                    "endmodule\n", "m")
                self.assertEqual(module.declares(module.items[0]), first in declaring)

    def test_refused(self) -> None:
        cases = {
            "module m; module n; endmodule endmodule": "入れ子",
            "module m; class c; endclass endmodule": "入れ子",
            "module m; assign w = (a; endmodule": "括弧",
            "module x; endmodule": "見つかりません",
            "module m; always_ff @(posedge clk) begin x <= 1; endmodule": "閉じていません",
        }
        for text, needle in cases.items():
            with self.subTest(text):
                with self.assertRaises(rtl.ReadError) as caught:
                    rtl.Module(text, "m")
                self.assertIn(needle, str(caught.exception))


    def test_columns_in_bytes(self) -> None:
        # Columns count UTF-8 bytes; blanking a comment must not move them.
        text = "module m(input logic clk);\n  /* 日本語 */ logic q; // é\nendmodule\n"
        module = rtl.Module(text, "m")
        self.assertEqual(module.word(module.locate(2, 25)), "q")
        self.assertEqual(text[rtl.offset(text, 2, 25):][:2], "q;")
        for line, column in ((0, 1), (2, 0), (2, 7), (2, 99), (9, 1)):  # (2, 7) is inside 日.
            self.assertEqual(rtl.offset(text, line, column), len(text), (line, column))
            self.assertIsNone(module.locate(line, column))


class Uses(unittest.TestCase):
    def how(self, statement: str, name: str = "q") -> list[str]:
        module = rtl.Module(f"module m(input logic clk);\n{statement}\nendmodule\n", "m")
        return [how for _, how in module.uses(name)]

    def test_reads(self) -> None:
        for statement in ("assign w = q;", "assign w = (q <= r);", "assign w = {q, r};", "assign w = x[q];",
                          "always_comb if (q) w = 1;", "always_comb case (q) 0: w = 1; endcase",
                          "always @(q) w = 1;", "always_comb w = $past(q);", "always_comb w = q ? a : b;",
                          "c: cover property (@(posedge clk) q |-> r);", "initial $display(\"%b\", q);",
                          "logic w = q;", "always_comb while (q) w = 1;"):
            with self.subTest(statement):
                self.assertEqual(self.how(statement), [""])
        # Not this q at all: a member of another name, a package's item, the port of an instance.
        for statement in ("assign w = s.q;", "assign w = p::q;", "sub u(.q(w));"):
            with self.subTest(statement):
                self.assertEqual(self.how(statement), [])

    def test_paths_through_the_top(self) -> None:
        # m.q and $root....q are this module's q itself; other.q is not.
        cases = {"always @(en) m.q = en;": ["="], "always_ff @(posedge clk) m.q <= en;": ["<="],
                 "assign w = m.q;": [""], "initial $root.tb.u[0].dut.q = 1'b0;": ["="], "initial u[0].q = 1'b0;": []}
        for statement, how in cases.items():
            with self.subTest(statement):
                self.assertEqual(self.how(statement), how)

    def test_writes(self) -> None:
        cases = {
            "always_ff @(posedge clk) q <= 1;": "<=",
            "always_comb q = 1;": "=",
            "assign q = 1;": "=",
            "always_comb q[i[0]] = 1;": "=",
            "always_comb q.a = 1;": "=",
            "always_comb {r, {q}} = 0;": "=",
            "always_comb {>>{q}} = r;": "=",
            "always_comb q += 1;": "+=",
            "always_comb q++;": "step",
            "always_comb --q;": "step",
            "initial set(q);": "call",
            "always_comb w = f(q);": "call",
            "initial $readmemh(\"f\", q);": "call",
            "sub u(q);": "call",
            "sub u(.q);": "call",
            "sub u(.a(q));": "call",
            "always_comb for (q = 0; q < 2; q++) w = 1;": "call",
            "always_comb case (s) q: w = 1; endcase": "=",
        }
        for statement, how in cases.items():
            with self.subTest(statement):
                self.assertIn(how, self.how(statement))


if __name__ == "__main__":
    unittest.main()
