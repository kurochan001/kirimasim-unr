"""modelgap: what the elaborated DUT does and the two-valued proof does not show (spec PR-02).

The table is checked with the real kirimasim when KIRIMASIM is set. A few of its circuits are also kept as
recorded ``--dump-sir=1`` texts in tests/fixtures/modelgap, so that the reader is tested without any tool.
To record them again: KIRIMASIM=... python3 tests/test_modelgap.py --record
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kirimasim_unr import modelgap

KIRIMASIM = os.environ.get("KIRIMASIM", "")
RECORDED = Path(__file__).resolve().parent / "fixtures" / "modelgap"
FUNCTION = "function automatic logic f(input logic i, e); return i ^ i ^ e; endfunction"
# name: (the body of ``module d(input logic clk, en, input logic [3:0] v)``, the kinds of gap it must show).
CASES = {
    # Combinational loops. The equations have one solution in all of them, so the fork proves with it.
    "loop": ("wire a, b; assign a = en & (b ^ b ^ en); assign b = a;", {"LOOP"}),
    "loop_self": ("wire a; assign a = a ^ a ^ en;", {"LOOP"}),
    "loop_star": ("logic a; wire b; assign b = a; always @(*) a = b ^ b ^ en;", {"LOOP"}),
    "loop_star_late": ("logic a; wire b; assign b = a; always @(*) a <= b ^ b ^ en;", {"LOOP"}),
    "loop_function": (f"wire a, b; {FUNCTION} assign b = a; assign a = f(b, en);", {"LOOP"}),
    "loop_ports": ("wire a, b; inv u(.i(b), .en, .o(a)); assign b = a;", {"LOOP"}),
    "loop_gates": ("wire a, b, q; xor (q, b, b); xor (a, q, en); buf (b, a);", {"LOOP"}),
    "loop_condition": ("logic a; wire b; assign b = a; always_comb begin a = en; if (b) a = en; end", {"LOOP"}),
    "loop_index": ("logic [3:0] a; wire [1:0] b; assign b = a[1:0]; always_comb a = 4'd1 << b;", {"LOOP"}),
    "loop_break": ("logic [3:0] a, b; assign b = a; always_comb begin a = 0; for (int i = 0; i < 4; i++) begin "
                   "if (b[i]) break; a[i] = v[i]; end end", {"LOOP"}),
    "loop_select": ("logic [1:0] a; wire b; assign b = a[0]; always_comb begin a = 0; a[b] = 1'b1; end", {"LOOP"}),
    "loop_local": ("function automatic logic [1:0] f(input logic [1:0] x); f[0] = x[1]; f[1] = x[0]; endfunction "
                   "wire [1:0] a, b; assign a = f(b); assign b = a;", {"LOOP"}),
    "loop_called": ("logic a; wire b; assign b = a; function void f; if (en) a = 1'b1; else a = b & en; endfunction "
                    "always_comb f;", {"LOOP"}),
    "loop_wide": ("wire [69999:0] a, b; assign a = b ^ b; assign b = a;", {"LOOP"}),
    # Not a loop: other bits, other outputs of the same block, or its own value after an assignment.
    "carry": ("wire [4:0] c; assign c = {v & c[3:0], en};", set()),
    "carry_loop": ("logic [4:0] c; always_comb begin c[0] = en; for (int i = 0; i < 4; i++) c[i+1] = c[i] & v[i]; end",
                   set()),
    "carry_sum": ("wire [4:0] c; assign c = {v + c[3:0], en};", {"LOOP"}),  # The sum may use every bit.
    "two_outputs": ("logic a, c; wire b; assign b = ~a; always_comb begin a = en; c = b; end", set()),
    "defaults": ("logic [1:0] s = 0, n; always_comb begin n = s; if (en) n = n + 1; end "
                 "always_ff @(posedge clk) s <= n;", set()),
    "chain": ("logic [3:0] s [0:3]; assign s[0] = v; "
              "for (genvar i = 1; i < 4; i++) assign s[i] = s[i-1] ^ 4'd1;", set()),
    "break": ("logic [1:0] a; always_comb begin a = 0; for (int i = 0; i < 4; i++) if (v[i]) begin a = 2'(i); break; "
              "end end", set()),
    "local_bits": ("function automatic logic [3:0] f(input logic [3:0] x); for (int i = 0; i < 4; i++) f[i] = x[3-i]; "
                   "endfunction wire [3:0] a; assign a = f(v);", set()),
    "memory": ("logic [31:0] m [0:4095], q; always_ff @(posedge clk) begin m[v] <= q; q <= m[{v, en}]; end", set()),
    "dynamic": ("logic [3:0] a; wire b; assign b = a[0]; always_comb begin a = 0; a[v[1:0]] = en; end", set()),
    "dynamic_only": ("logic [3:0] a; wire b; always_comb a[v[1:0]] = en; assign b = a[0];", set()),
    "casez": ("logic a; always_comb casez (v) 4'b1???: a = en; default: a = 0; endcase", set()),
    # A process that is not run again.
    "stale_self": ("logic a; always_comb a = a ^ a ^ en;", {"LOOP", "STALE"}),
    "stale_order": ("logic a, b; always_comb begin b = a; a = en; end", {"STALE"}),
    "stale_dynamic": ("logic [3:0] a; logic b; always_comb begin a[v[1:0]] = en; b = a[0]; end", {"STALE"}),
    "stale_element": ("logic m [0:3], b; always_comb begin m[v[1:0]] = en; b = m[0]; end", {"STALE"}),
    "stale_branch": ("logic a, b; always_comb begin if (en) a = v[0]; b = a; end", {"STALE"}),
    # always_comb waits for what a function reads, not for what a task reads.
    "stale_task": ("logic a; task t; a = en; endtask always_comb t;", {"STALE"}),
    "stale_called": ("logic a, b; function void f; a = en; endfunction always_comb begin b = a; f; end", {"STALE"}),
    "called_first": ("logic a, b; function void f; if (en) a = v[0]; else a = v[1]; endfunction "
                     "always_comb begin f; b = a; end", set()),
    "stale_star": ("logic a, b; always @(*) begin b = a; a = en; end", {"STALE"}),
    "stale_list": ("logic a, s = 0; always_ff @(posedge clk) s <= en; always @(en) a = s;", {"STALE"}),
    "stale_function": ("logic a, s = 0; function logic f(input logic i); return i & s; endfunction "
                       "always_ff @(posedge clk) s <= en; always @(*) a = f(en);", {"STALE"}),
    "full_list": ("logic a, s = 0; always_ff @(posedge clk) s <= en; always @(en or s) a = s & en;", set()),
    "constant_list": ("logic a; logic [3:0] t = 4'd6; always @(v) a = t[v[1:0]];", set()),
    # A process that may never run.
    "never": ("logic a, s = 0; always_ff @(posedge clk) s <= s; always @(*) a = s;", {"NEVER_RUN"}),
    "never_constant": ("logic a; always @(*) a = 1'b0;", {"NEVER_RUN"}),
    "never_own": ("logic a, s = 0; always_ff @(posedge clk) s <= s; always @(*) begin a = s; a = ~a; end",
                  {"NEVER_RUN"}),
    "never_two_state": ("logic a; bit s; always_ff @(posedge clk) s <= s; always @(*) a = s;", {"NEVER_RUN"}),
    # Two processes that wait for each other, directly and through a wire that is X until both have run.
    "never_pair": ("logic a, b, c, s = 0; always_ff @(posedge clk) s <= s; always @(*) begin a = s; c = b; end "
                   "always @(*) b = a;", {"NEVER_RUN"}),
    "never_ring": ("logic a, b, c, s = 0; wire w; always_ff @(posedge clk) s <= s; assign w = c & en; "
                   "always @(*) begin a = s; b = w; end always @(*) c = a;", {"NEVER_RUN"}),
    # What it waits for stays X until the first clock edge, but one output needs no clock edge.
    "never_register": ("logic a, b, r; always_ff @(posedge clk) r <= en; always @(*) begin a = 1'b1; b = r; end",
                       {"NEVER_RUN"}),
    "never_sum": ("logic a, b, r, s = 0; wire [1:0] n; always_ff @(posedge clk) begin r <= en; s <= s; end "
                  "assign n = {1'b0, r} + {1'b0, en}; always @(*) begin a = s; b = n[0]; end", {"NEVER_RUN"}),
    "never_latch": ("logic a, b, q, s = 0; always_ff @(posedge clk) s <= s; always_latch if (en) q = v[0]; "
                    "always @(*) begin a = s; b = q; end", {"NEVER_RUN"}),
    "never_two_state_wire": ("logic a; bit w; assign w = en; always @(*) a = w;", {"NEVER_RUN"}),
    "never_scheduled": ("logic a, s = 0; always_ff @(posedge clk) s <= s; always @(s) a <= s;", {"NEVER_RUN"}),
    "star": ("logic a; always @(*) a = en;", set()),
    "star_chain": ("logic a, b, c; always @(*) c = b; always @(*) b = a; always @(*) a = en;", set()),
    "star_chain_down": ("logic a, b, c; always @(*) a = en; always @(*) begin b = a; c = 1'b0; end", set()),
    "star_state_wire": ("logic a, b, s = 0; wire w; assign w = s; always_ff @(posedge clk) s <= en; "
                        "always @(*) begin a = w; b = s; end", set()),
    "star_both_ways": ("logic a, b, c; always @(*) begin a = v[0]; c = b; end always @(*) b = a;", set()),
    "star_register": ("logic a, r; always_ff @(posedge clk) r <= en; always @(*) a = r;", set()),
    "star_mixed": ("logic a, r; wire go; always_ff @(posedge clk) r <= en; assign go = r & en; "
                   "always @(*) a = go ^ r;", set()),
    "star_initial": ("logic a, b, s; initial s = 0; always @(posedge clk) s <= s; "
                     "always @(*) begin a = s; b = 1'b1; end", set()),
    "star_state": ("logic a, s = 0; always_ff @(posedge clk) s <= en; always @(*) a = s & en;", set()),
    "star_wire": ("logic a, s = 0; wire w; assign w = s; always_ff @(posedge clk) s <= en; always @(*) a = w;", set()),
    "comb_state": ("logic a, s = 0; always_ff @(posedge clk) s <= en; always_comb a = s;", set()),
    # The order of two clocked processes.
    "order": ("logic a = 0, q = 0; always @(posedge clk) a = en; always @(posedge clk) q <= a;", {"ORDER"}),
    "order_wire": ("logic a = 0, q = 0; wire w; assign w = ~a; always @(posedge clk) a = en; "
                   "always @(posedge clk) q <= w;", {"ORDER"}),
    "order_own": ("logic a = 0, q = 0; always @(posedge clk) begin a = en; q <= a; end", set()),
    "order_next": ("logic a = 0, n; always_comb n = ~a; always @(posedge clk) a = n;", set()),
    # Initial values from signals.
    "initial": ("logic s = en;", {"INITIAL"}),
    "initial_constant": ("logic [3:0] m [0:3]; initial for (int i = 0; i < 4; i++) m[i] = 4'(i);", set()),
    # Assertions that write.
    "action": ("logic a = 0; p: assert property (@(posedge clk) !en) else a = 1'b1;", {"ACTION"}),
    "action_pass": ("logic a = 0; p: cover property (@(posedge clk) en) a <= 1'b1;", {"ACTION"}),
    "action_message": ("p: assert property (@(posedge clk) !en) else $error(\"%0d\", v);", set()),
    # Operators that make X.
    "div": ("wire [3:0] a; assign a = 4'd8 / v;", {"MAKES_X"}),
    "mod": ("logic [3:0] a = 0; always_ff @(posedge clk) a <= a % v;", {"MAKES_X"}),
    "pow": ("wire signed [3:0] a; assign a = $signed(v) ** $signed(v);", {"MAKES_X"}),
    "div_cover": ("c: cover property (@(posedge clk) v / v == 1);", {"MAKES_X"}),
    "div_function": ("function automatic logic [3:0] f(input logic [3:0] x); return 4'd8 / x; endfunction "
                     "wire [3:0] a; assign a = f(v);", {"MAKES_X"}),
    "div_constant": ("localparam N = 3; wire [3:0] a; assign a = v / N + v % 4'd5;", set()),
    "pow_unsigned": ("wire [3:0] a; assign a = v ** v;", set()),
    # What the reader does not know.
    "delay": ("wire a; assign #1 a = en;", {"UNREADABLE"}),
    "waits": ("logic a = 0; always begin #1; a = en; end", {"UNREADABLE"}),
    "drivers": ("wire a; assign a = en; assign a = v[0];", {"UNREADABLE"}),
    "random": ("logic a; always_comb a = $random;", {"UNREADABLE"}),
    "assertions": ("logic a; always_comb begin a = en; assert (v != 3) else $error(\"x\"); end "
                   "p: assert property (@(posedge clk) disable iff (en) v[0] |=> $past(v[0]));", set()),
}
KEPT = ("loop", "stale_list", "never", "order", "initial", "div", "delay", "carry", "defaults")


def source(name: str) -> bytes:
    return (f"module d(input logic clk, en, input logic [3:0] v);\n  {CASES[name][0]}\nendmodule\n"
            "module inv(input wire i, en, output wire o);\n  assign o = i ^ i ^ en;\nendmodule\n").encode()


def look(name: str) -> tuple[modelgap.Check, str]:
    with tempfile.TemporaryDirectory(prefix="kirimasim-unr-modelgap-") as directory:
        result = modelgap.check(Path(KIRIMASIM).resolve(), "d", source(name), Path(directory))
        return result, (Path(directory) / modelgap.DESIGN).read_text(encoding="utf-8")


def kinds(gaps) -> set[str]:
    return {gap.kind for gap in gaps}


class Recorded(unittest.TestCase):
    def test_kept_designs(self) -> None:
        for name in KEPT:
            with self.subTest(name=name):
                text = (RECORDED / f"{name}.sir").read_text(encoding="utf-8")
                self.assertEqual(kinds(modelgap.gaps(modelgap.parse(text))), CASES[name][1])

    def test_messages_name_the_place(self) -> None:
        def message(name: str) -> str:
            return modelgap.gaps(modelgap.parse((RECORDED / f"{name}.sir").read_text(encoding="utf-8")))[0].message
        self.assertIn("組み合わせループ（d.a、d.b）", message("loop"))
        self.assertIn("d.always0（2 行目）は、d.s が変わっても", message("stale_list"))
        self.assertIn("d.a を、d.always1（2 行目）が", message("order"))
        self.assertIn("の /（2 行目）", message("div"))

    def test_other_texts(self) -> None:
        good = (RECORDED / "loop.sir").read_text(encoding="utf-8")
        for text in ("", "sir 2 design{}", "sir 1", "sir 1 slot{}", "; sir format 0\n", good[:len(good) // 2],
                     good + "x", good.replace("[", "(", 1), "sir 1 design{a=];}"):
            with self.subTest(text=text[:30]), self.assertRaises(modelgap.Unreadable):
                modelgap.parse(text)

    def test_an_unknown_instruction_is_a_gap(self) -> None:
        text = (RECORDED / "carry.sir").read_text(encoding="utf-8")
        self.assertIn("op=and;", text)
        self.assertEqual(kinds(modelgap.gaps(modelgap.parse(text.replace("op=and;", "op=new.op;")))), {"UNREADABLE"})

    def test_a_missing_field_is_unavailable(self) -> None:
        # A simulator that prints the design without what the reader needs.
        text = (RECORDED / "carry.sir").read_text(encoding="utf-8").replace("viewOf=none;", "")
        with tempfile.TemporaryDirectory(prefix="kirimasim-unr-modelgap-") as directory:
            tool = Path(directory) / "tool"
            tool.write_text(f"#!{sys.executable}\nprint({text!r})\n", encoding="utf-8")
            tool.chmod(0o755)
            result = modelgap.check(tool, "d", b"", Path(directory))
        self.assertEqual((result.record["status"], kinds(result.gaps)), (modelgap.UNAVAILABLE, {"UNAVAILABLE"}))

    def test_the_step_limit(self) -> None:
        text = (RECORDED / "carry.sir").read_text(encoding="utf-8")
        limit, modelgap.STEP_LIMIT = modelgap.STEP_LIMIT, 2
        try:
            self.assertEqual(kinds(modelgap.gaps(modelgap.parse(text))), {"UNREADABLE"})
        finally:
            modelgap.STEP_LIMIT = limit


@unittest.skipUnless(KIRIMASIM and os.access(KIRIMASIM, os.X_OK),
                     "未実施: KIRIMASIM に kirimasim を指定すると、展開した設計の読み取りを実出力で確かめます")
class RealElaboration(unittest.TestCase):
    def test_cases(self) -> None:
        with ThreadPoolExecutor(8) as pool:
            for name, (result, _) in zip(CASES, pool.map(look, CASES)):
                with self.subTest(name=name):
                    self.assertEqual(result.record["status"], modelgap.CHECKED, result.gaps)
                    self.assertEqual(kinds(result.gaps), CASES[name][1], result.gaps)

    def test_the_kept_designs_are_current(self) -> None:
        for name in KEPT:
            with self.subTest(name=name):
                self.assertEqual(look(name)[1], (RECORDED / f"{name}.sir").read_text(encoding="utf-8"))


if __name__ == "__main__":
    if sys.argv[1:] != ["--record"]:
        unittest.main()
    for kept in KEPT:
        (RECORDED / f"{kept}.sir").write_text(look(kept)[1], encoding="utf-8")
