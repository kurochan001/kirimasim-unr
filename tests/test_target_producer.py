"""Optional D6 simulator-side prototype. Compare with the original hand-written tables."""

from functools import cache
import itertools
import json
import os
import random
import re
from pathlib import Path
import subprocess
import tempfile
import unittest

from kirimasim_unr import targets
from support import REPO, sha256_file

GENERATOR = os.environ.get("UNR_TARGETS")
# The source that UNR_TARGETS was built from: src/targets/producer.cpp for the one of kirimasim.
SOURCE = Path(os.environ.get("UNR_TARGETS_SOURCE") or REPO / "tools/targets/main.cpp")


@cache
def extended_producer():
    """The archived prototype and the first bundled release use the 0.1 subset."""
    table = subprocess.check_output([GENERATOR, "fsm_seen", "clk", str(REPO / "docs/example-u3/fsm_seen.sv")],
                                    timeout=30)
    return not json.loads(table)["generator"]["version"].startswith("0.1/")


def design(body):
    return f"""module m(input logic clk, en);
  logic x = 1'b0;
  always_ff @(posedge clk) begin
    x <= 1'b0;
    {body}
  end
endmodule
"""


def previous(condition):
    """x is the previous en, initially zero, whichever side the if takes."""
    return f"""module m(input logic clk, en);
  logic x = 1'b0;
  always_ff @(posedge clk) begin
    if ({condition}) x <= en;
    else x <= en;
  end
endmodule
"""


X = "1'bx"
# A bitwise condition, the logical one with the same value in the same columns, and that value for (en, x).
BITWISE = (
    ("en &  x", "en && x", lambda en, x: 0 if 0 in (en, x) else X if X in (en, x) else 1),
    ("en |  x", "en || x", lambda en, x: 1 if 1 in (en, x) else X if X in (en, x) else 0),
    ("en ^  x", "en != x", lambda en, x: X if X in (en, x) else int(en != x)),
    ("~x", "!x", lambda en, x: X if x == X else 1 - x),
)


def vector(bounds, high, low):
    """While en is high, q counts 0, 1, 2, 3, 1, 2, ... The other statements read its two bits."""
    return f"""module m(input logic clk, en);
  logic [{bounds}] q = 2'd0; logic x = 1'b0;
  always_ff @(posedge clk) begin
    if (en) case (q) 2'd0: q <= 2'd1; 2'd1: q <= 2'd2; 2'd2: q <= 2'd3; default: q <= 2'd1; endcase
    if (q[{high}]) x <= q[{low}];
    if (~q[{high}] & q[{low}]) x <= 1'b0;
    case (q[{low}]) 1'b1: x <= en; endcase
  end
endmodule
"""


def counter(value, condition="c == 4'd3"):
    return f"""module m(input logic clk, en);
  logic [3:0] c = 4'd0; logic x = 1'b0;
  always_ff @(posedge clk) begin
    if ({condition}) x <= en;
    if (en) c <= {value};
  end
endmodule
"""


# The right side of an assignment, and its value for (c, x) before it is cut to four bits.
VALUES = (
    ("c + 4'd1", lambda c, x: c + 1),
    ("c - 4'd1", lambda c, x: c - 1),
    ("c + 1", lambda c, x: c + 1),
    ("4'd3 - c", lambda c, x: 3 - c),
    ("c + x + 4'd3", lambda c, x: c + x + 3),
    ("c - (4'd3 - x)", lambda c, x: c - 3 + x),
    ("c + (x && c[0]) + 1", lambda c, x: c + (x and c % 2) + 1),
    ("'0 - c - 4'd13", lambda c, x: -c - 13),
    ("'1 - 4'd12 - c", lambda c, x: 3 - c),
    ("-(c + 4'd13)", lambda c, x: -(c + 13)),
    ("c * 4'd2 + 1", lambda c, x: c * 2 + 1),
    ("{c[2:0], !c[3]}", lambda c, x: c * 2 + (c < 8)),
    ("{2'd0, {2{!c[0]}}}", lambda c, x: 0 if c % 2 else 3),
    ("c[1:0] + 4'd3", lambda c, x: c % 4 + 3),
    ("c << 1 | 4'd1", lambda c, x: c << 1 | 1),
    ("(c >> 1) + 4'd3", lambda c, x: (c >> 1) + 3),
    ("(c >>> 1) + (c <<< 1) + 4'd3", lambda c, x: (c >> 1) + (c << 1) + 3),
    ("c ^ 4'd3", lambda c, x: c ^ 3),
    ("~c & 4'd3", lambda c, x: ~c & 3),
    ("c ~^ 4'd12", lambda c, x: ~(c ^ 12)),
    ("{~|c, !(|c)}", lambda c, x: 0 if c else 3),
    ("{^c, &c} ^ 4'd3", lambda c, x: (c.bit_count() % 2 * 2 + (c == 15)) ^ 3),
    ("{~&c, ~^c}", lambda c, x: (c != 15) * 2 + (c.bit_count() + 1) % 2),
    ("{4'd3 > c, c < 4'd3}", lambda c, x: 3 if c < 3 else 0),
    ("{4'd2 >= c, c <= 4'd2}", lambda c, x: 3 if c <= 2 else 0),
    ("4'(c == 4'd0) * 3", lambda c, x: 3 * (c == 0)),
)


def constants(declaration="", initial="4'd0", zero="4'd0", last="4'd3", high="1'b1", bit="0", step="1"):
    """The defaults are as long as the names in NAMED, which leaves every column in place."""
    return f"""module m(input logic clk, en);
  {declaration} logic [3:0] c = {initial}; logic x = 1'b0;
  always_ff @(posedge clk) begin
    if (c == {last} && {high}) x <= c[{bit}];
    case (c) {zero}: x <= en; {last}: c <= {zero}; endcase
    if (en && c[{bit}] == {high}) c <= c + {step}; else if (en) c <= c + {step};
    if ({high}) x <= {high};
  end
endmodule
"""


NAMED = {"initial": "ZERO", "zero": "ZERO", "last": "LAST", "high": "HIGH", "bit": "B", "step": "S"}


def wired(declaration, condition="w"):
    return f"""module m(input logic clk, en);
  logic [3:0] c = 4'd0; logic x = 1'b0; {declaration}
  always_ff @(posedge clk) begin
    if ({condition}) x <= en;
    if (en) c <= c + 1;
  end
endmodule
"""


# Continuous assignments, a condition on them, and its value for (c, x, en).
ASSIGNS = (
    ("logic w; assign w = c == 4'd3;", "w", lambda c, x, en: c == 3),
    ("wire w; assign w = en ? c[1] : c[0];", "w", lambda c, x, en: c >> 1 & 1 if en else c & 1),
    ("wire w; assign w = c[3] ? (x ? en : c[0]) : c[2] ? c[1] : c > 4'd2;", "!w",
     lambda c, x, en: not ((en if x else c & 1) if c >> 3 else c >> 1 & 1 if c >> 2 else c > 2)),
    ("wire w; assign w = |{2{2'(!(c[0] & (en ? c[1] : x)))}} & ((en ? c[2] : x) ? 1'b1 : c[3]);", "w",
     lambda c, x, en: not (c & 1 and (c >> 1 & 1 if en else x)) and ((c >> 2 & 1 if en else x) or c >> 3)),
    ("logic w; wire [1:0] v; assign w = v == 2'd1; assign v = {c[2], x} ^ 2'd3;", "w && v != 2'd3",
     lambda c, x, en: ((c >> 2 & 1) * 2 + x) ^ 3 == 1),
    ("localparam logic [3:0] TOP = 4'd9; wire w, v; assign w = c == TOP, v = !w;", "~v ^ x", lambda c, x, en: (c == 9) ^ x),
)


# always_comb blocks, a condition on what they assign, and its value for (c, x, en).
COMBS = (
    ("logic w; always_comb w = c == 4'd3;", "w", lambda c, x, en: c == 3),
    ("logic w; always_comb begin w = c[0]; if (en) w = c[1]; end", "w", lambda c, x, en: c >> 1 & 1 if en else c & 1),
    ("logic w; always_comb if (c[3]) w = x ? en : c[0]; else if (c[2]) w = c[1]; else w = c > 2;", "!w",
     lambda c, x, en: not ((en if x else c & 1) if c >> 3 else c >> 1 & 1 if c >> 2 else c > 2)),
    ("logic [1:0] v; always_comb case (c[1:0]) 0, 3: v = 2; 2'd1: if (x) v = 1; else v = 2; default: v = 2 - en; endcase", "v == 1",
     lambda c, x, en: (2, x or 2, 2 - en, 2)[c % 4] == 1),
    # What the block has assigned already is read as it is then. Another block and an assign read the result.
    ("logic [3:0] n; logic w, v; wire a; assign a = v ^ x; always_comb begin n = c; n = n + 3; w = n[0]; if (w) begin n = 0; end end "
     "always_comb begin v = n > 9; ; end", "a && !w", lambda c, x, en: c % 2 and ((c + 3) % 16 > 9) ^ x),
    # Not a loop: the block computes w for the assign, and v from its result.
    ("logic w, v, t; wire a; assign a = w ^ x; always_comb begin t = c[1]; w = t; t = a & en; v = t; end", "v", lambda c, x, en: (c >> 1 & 1 ^ x) & en),
    ("logic [3:0] n; logic ok; assign ok = c < 12 || en; always_comb begin begin if (ok) n = c; else n = 4'd15; end end",
     "&n", lambda c, x, en: c == 15 or not (c < 12 or en)),
)


def states(declaration="", kind="logic [1:0]", idle="2'd0", run="2'd1", done="2'd2", cast="", ports="input logic clk, en", before=""):
    """s goes 0, 1, 2, 0 while en is high. The defaults are as long as the names in ENUM."""
    return f"""{before}module m({ports});
  {declaration} {kind} s = {idle}; logic x = 1'b0;
  always_ff @(posedge clk) begin
    case (s) {idle}: if (en) s <= {run}; {run}: s <= {done}; default: s <= {idle}; endcase
    if (s == {done} || {run} < s && x) x <= en;
    if (s != {idle} && s[0]) x <= {run} == s; else x <= {cast}(en) == s;
  end
endmodule
"""


# The names are padded to the width of what they stand for, which leaves every column in place.
ENUM = {"kind": "state_t    ", "idle": "IDLE", "run": "RUN_", "done": "DONE", "cast": "state_t'"}
PLAIN = {"kind": "logic [1:0]", "cast": "2'      "}
STATES = "typedef enum logic [1:0] {IDLE, RUN_, DONE} state_t;"


def ones(value):
    return value.bit_count()


# A condition on the counter c, how the table writes it, and its value for (c, x).
CONDITIONS = (
    ("c < 4'd9", "(c < 4'd9)", lambda c, x: c < 9),
    ("4'd12 <= c", "(4'd12 <= c)", lambda c, x: c >= 12),
    ("c[2:1] > c[1:0]", "(c[2:1] > c[1:0])", lambda c, x: (c >> 1) % 4 > c % 4),
    ("c[0] >= x", "(c[0] >= x)", lambda c, x: c % 2 >= x),
    # A number without a size gets the width of the other side.
    ("c > 10", "(c > 4'd10)", lambda c, x: c > 10),
    ("c != 0", "(c != 4'd0)", lambda c, x: c != 0),
    ("15 == c", "(4'd15 == c)", lambda c, x: c == 15),
    ("c <= 32'd5", "(c <= 4'd5)", lambda c, x: c <= 5),
    ("c == '1", "(c == 4'd15)", lambda c, x: c == 15),
    ("'0 != c[3:2]", "(2'd0 != c[3:2])", lambda c, x: c > 3),
    ("(c < 9) == 0", "((c < 4'd9) == 1'd0)", lambda c, x: c >= 9),
    ("c[3:2] == 2'd1", "(c[3:2] == 2'd1)", lambda c, x: c >> 2 == 1),
    ("c[3:1]", "c[3:1]", lambda c, x: c > 1),
    ("&c", "&(c)", lambda c, x: c == 15),
    ("|c[3:1]", "|(c[3:1])", lambda c, x: c > 1),
    ("^c", "^(c)", lambda c, x: ones(c) % 2),
    ("~&c[1:0]", "~&(c[1:0])", lambda c, x: c % 4 != 3),
    ("~|c", "~|(c)", lambda c, x: c == 0),
    ("~^c", "~^(c)", lambda c, x: ones(c) % 2 == 0),
    ("&c[1:0] & ~|c[3:2] | ^c == x", "((&(c[1:0]) & ~|(c[3:2])) | (^(c) == x))", lambda c, x: c == 3 or ones(c) % 2 == x),
)


@unittest.skipUnless(GENERATOR, "UNR_TARGETS に生成器を指定")
class Producer(unittest.TestCase):
    def invoke(self, dut: Path, top="m", clock="clk", ok=True, *, toggle=False):
        flags = ["--toggle"] if toggle else []
        run = subprocess.run([GENERATOR, *flags, top, clock, str(dut)], capture_output=True, timeout=30)
        if not ok:
            self.assertEqual(run.returncode, 2, run.stdout)
            self.assertTrue(run.stderr)
            self.assertFalse(run.stdout)
            return None
        self.assertEqual(run.returncode, 0, run.stderr)
        data = json.loads(run.stdout)
        self.assertEqual(data["source_sha256"], sha256_file(dut))
        self.assertEqual((data["top"], data["clock"]), (top, clock))
        self.assertEqual(data["definitions"], "code-2" if toggle else "code-1")
        self.assertIn(sha256_file(SOURCE), data["generator"]["version"])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "table.json"
            path.write_bytes(run.stdout)
            targets.load(path, str(path))
        return data["targets"]

    def test_original_tables(self):
        def by_position(rows):
            positions = {r["id"]: (r["line"], r["column"], r["kind"], r["ordinal"], r["arm"]) for r in rows}
            return {positions[r["id"]]: positions.get(r.get("parent")) for r in rows}

        for top, folder in (("fsm_seen", "docs/example-u3"), ("c01", "tests/fixtures/u3a/c01")):
            with self.subTest(top=top):
                root = REPO / folder
                reference = json.loads((root / "targets.json").read_bytes())["targets"]
                actual = self.invoke(root / f"{top}.sv", top)
                self.assertEqual(len(actual), len(reference))
                self.assertEqual(by_position(actual), by_position(reference))

    def test_nested_else_and_byte_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            line = "/* あ */ if (en) x <= 1'b1; else if (!x) x <= en;"
            dut.write_text(design(line), encoding="utf-8")
            points = self.invoke(dut)
            outer, inner = [p for p in points if p["arm"] == "false"]
            self.assertEqual(outer["column"], 1 + ("    " + line).encode().index(b"if"))
            nested = next(p for p in points if p["column"] == inner["column"] and p["kind"] == "line")
            self.assertEqual(nested["parent"], outer["id"])
            self.assertEqual(nested["condition"], outer["condition"])
            self.assertIn(outer["condition"], inner["condition"])

    def test_implicit_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            dut.write_text(design("case (en) 1'b1: x <= en; endcase"), encoding="utf-8")
            arms = [(p["arm"], p["ordinal"]) for p in self.invoke(dut) if p["kind"] == "branch"]
            self.assertEqual(arms, [("0", 0), ("default", 1)])

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_nested_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dut = root / "m.sv"
            dut.write_text(design("""/* 条件 */ if (en) x <= 1'b1;
    else case (x) 1'b1: x <= en; endcase"""), encoding="utf-8")
            rows = self.invoke(dut)
            rng = random.Random(20261217)
            for drive in ([1, 0, 0], [0] * 4, [1] * 4, [rng.randrange(2) for _ in range(64)]):
                with self.subTest(drive=drive):
                    hits = self.compare_counts(root, rows, drive)
                    # x before the edge is the previous en, initially zero.
                    falling = sum(before and not now for before, now in zip([0] + drive, drive))
                    self.assertEqual(self.arms(rows, hits),
                                     {"true": sum(drive), "false": drive.count(0),
                                      "0": falling, "default": drive.count(0) - falling})

    def test_bitwise_operators(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for bitwise, logical, _ in BITWISE:
                with self.subTest(bitwise):
                    tables = []
                    for condition in (bitwise, logical):
                        dut.write_text(previous(condition), encoding="utf-8")
                        tables.append(self.invoke(dut))
                    self.assertEqual(len(tables[0]), 5)
                    # The operator stays as written. Nothing else differs from the logical one.
                    self.assertNotEqual(tables[0], tables[1])
                    for a, b in ((" & ", " && "), (" | ", " || "), (" ^ ", " != "), ("~(", "!(")):
                        for row in tables[0]:
                            row["condition"] = row["condition"].replace(a, b)
                    self.assertEqual(tables[0], tables[1])
            # Nested, under a comparison, beside a constant, as the selector of a case, and as a wider value.
            for body in ("if ((en & x) & !x) x <= en;", "if ((en & x) == 1'b1) x <= en;", "if (en & 1'b1) x <= en;",
                         "if ((en == x) & (en || x)) x <= en;", "case (en & x) 1'b1: x <= en & x; endcase",
                         "if (~(en | ~x) ^ x) x <= ~en;", "if (~en == (x | 1'b0)) x <= en ^ x;",
                         "case (~en) 1'b1: x <= en; 1'b0: x <= ~x; endcase"):
                with self.subTest(body=body):
                    dut.write_text(design(body), encoding="utf-8")
                    self.invoke(dut)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_bitwise_counts(self):
        rng = random.Random(20261222)
        # An unknown that the other operand masks leaves the condition known.
        masked = {"en &  x": [0, X, 0, 1, 1], "en |  x": [1, X, 1, 0, 0]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for condition, _, value in BITWISE:
                (root / "m.sv").write_text(previous(condition), encoding="utf-8")
                rows = self.invoke(root / "m.sv")
                for drive in ([1, 1, 0, 1], [0] * 4, [1] * 4, [rng.randrange(2) for _ in range(64)],
                              *([masked[condition]] if condition in masked else [])):
                    with self.subTest(condition=condition, drive=drive):
                        values = [value(en, x) for en, x in zip(drive, [0] + drive)]
                        self.assertNotIn(X, values)
                        hits = self.compare_counts(root, rows, drive)
                        self.assertEqual(self.arms(rows, hits), {"true": values.count(1), "false": values.count(0)})

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_unknown_condition_fails_the_count_comparison(self):
        # if takes the false side on X, and !(X) does not match. The comparison of the counts must show it,
        # for a bitwise operator as for a logical one, so that UNR does not use the table (TARGET_COUNT_MISMATCH).
        rng = random.Random(20261223)
        drive = [1, X, X, 0] + [rng.choice((0, 1, X)) for _ in range(60)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bitwise, logical, value in BITWISE:
                values = [value(en, x) for en, x in zip(drive, [0] + drive)]
                self.assertIn(X, values)
                for condition in (bitwise, logical):
                    with self.subTest(condition=condition):
                        (root / "m.sv").write_text(previous(condition), encoding="utf-8")
                        rows = self.invoke(root / "m.sv")
                        counts, hits = self.measure(root, rows, drive)
                        self.assertEqual(self.arms(rows, counts),
                                         {"true": values.count(1), "false": values.count(0) + values.count(X)})
                        self.assertEqual(self.arms(rows, hits), {"true": values.count(1), "false": values.count(0)})

    # The bounds, and the indices of the most and the least significant bit of a two-bit vector.
    RANGES = (("1:0", 1, 0), ("0:1", 0, 1), ("4:3", 4, 3), ("3:4", 3, 4))

    def test_bit_select(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for bounds, high, low in self.RANGES:
                with self.subTest(bounds=bounds):
                    dut.write_text(vector(bounds, high, low), encoding="utf-8")
                    conditions = {(p["line"], p["arm"]): p["condition"] for p in self.invoke(dut)}
                    # The index stays as declared: a monitor in the module reads the same bit.
                    self.assertEqual(conditions[5, "true"], f"(1'b1) && (q[{high}])")
                    self.assertEqual(conditions[6, "true"], f"(1'b1) && ((~(q[{high}]) & q[{low}]))")
                    self.assertEqual(conditions[7, "0"], f"(1'b1) && (q[{low}] == 1'd1)")

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_bit_select_counts(self):
        rng = random.Random(20261223)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bounds, high, low in self.RANGES:
                (root / "m.sv").write_text(vector(bounds, high, low), encoding="utf-8")
                rows = self.invoke(root / "m.sv")
                for drive in ([1] * 5, [rng.randrange(2) for _ in range(64)]):
                    with self.subTest(bounds=bounds, drive=drive):
                        q, before = 0, []
                        for en in drive:
                            before.append(q)
                            q = (q % 3 + 1) if en else q
                        hits = self.compare_counts(root, rows, drive)
                        taken = {(p["line"], p["arm"]): hits[p["id"]] for p in rows if p["line"] > 4 and p["arm"]}
                        upper, lower = sum(q >= 2 for q in before), sum(q == 1 for q in before)
                        odd = sum(q % 2 for q in before)
                        # 01 and 10 must differ in number, or swapped bits would go unnoticed.
                        self.assertNotEqual(before.count(1), before.count(2))
                        self.assertEqual(taken, {(5, "true"): upper, (5, "false"): len(drive) - upper,
                                                 (6, "true"): lower, (6, "false"): len(drive) - lower,
                                                 (7, "0"): odd, (7, "default"): len(drive) - odd})

    def test_unsupported_selects(self):
        # Only one bit of a named signal, at a constant index inside its declared range.
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"

            def write(declaration, statement):
                dut.write_text(design(statement).replace("  logic x", f"  {declaration}; logic x"), encoding="utf-8")

            # The same declarations with a select that is supported.
            for declaration, index in (("logic [1:0] q", "1"), ("logic [1:0] q", "1'b0"), ("logic [4:3] q", "3"),
                                       ("logic [1:-1] q", "0"), ("logic [0:0] q", "0")):
                write(declaration, f"if (q[{index}]) x <= en;")
                self.invoke(dut)
            write("logic [4:1] q", "x <= q[2:1];")
            self.invoke(dut)
            for declaration, statement in (
                    *(("logic [1:0] q", body) for body in (
                        "if (q[2]) x <= en;", "if (q[-1]) x <= en;", "if (q[1'bx]) x <= en;", "if (q[2'sd3]) x <= en;",
                        "if (q[32'hffffffff]) x <= en;", "if (q['0]) x <= en;", "if (q[en]) x <= en;",
                        "if (q[0 + 1]) x <= en;",
                        "if (q[0+:1]) x <= en;", "if (q[1-:1]) x <= en;", "if (q[0] == 2'd1) x <= en;",
                        "if (~q[0] == 2'd1) x <= en;", "case (q[0]) 2'd1: x <= en; endcase", "if (en[0]) x <= en;",
                        "x <= q[2];", "q[0] <= en;", "if (en) q[1] <= en;")),
                    ("logic [4:1] q", "x <= q[2:0];"), ("logic [4:1] q", "x <= q[5:1];"),
                    ("logic [4:3] q", "if (q[0]) x <= en;"), ("logic [1:-1] q", "if (q[-1]) x <= en;"),
                    ("logic [1:0][1:0] q", "if (q[1]) x <= en;"), ("logic [1:0][1:0] q", "if (q[1][0]) x <= en;"),
                    ("logic [1:0][0:0] q", "if (q[1]) x <= en;")):
                with self.subTest(declaration=declaration, statement=statement):
                    write(declaration, statement)
                    self.invoke(dut, ok=False)

    def test_right_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            dut.write_text(counter("c"), encoding="utf-8")
            plain = self.invoke(dut)
            self.assertEqual(len(plain), 8)
            for value, _ in VALUES:
                with self.subTest(value=value):
                    dut.write_text(counter(value), encoding="utf-8")
                    # The right side of an assignment is not part of the table.
                    self.assertEqual(self.invoke(dut), plain)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_right_side_counts(self):
        rng = random.Random(20261224)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for text, value in VALUES:
                (root / "m.sv").write_text(counter(text), encoding="utf-8")
                rows = self.invoke(root / "m.sv")
                for drive in ([1] * 40, [rng.randrange(2) for _ in range(64)]):
                    with self.subTest(value=text, drive=drive):
                        c, x, threes = 0, 0, 0
                        for en in drive:
                            threes += c == 3
                            c, x = value(c, x) % 16 if en else c, en if c == 3 else x
                        self.assertGreater(threes, 0)  # Otherwise the first if shows nothing about c.
                        hits = self.compare_counts(root, rows, drive)
                        taken = {(p["line"], p["arm"]): hits[p["id"]] for p in rows if p["arm"]}
                        self.assertEqual(taken, {(4, "true"): threes, (4, "false"): len(drive) - threes,
                                                 (5, "true"): sum(drive), (5, "false"): drive.count(0)})

    def test_unsupported_right_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for text in (
                    # What only the right side may use does not belong in a condition.
                    *(counter("c", condition) for condition in (
                        "c + 4'd1", "c + 4'd1 == 4'd3", "4'd3 != c - 4'd1", "!(c - 4'd1)", "en && c + 4'd1",
                        "en + x", "(en - x) == 1'b1", "~(en + x)", "en * x", "en ~^ x",
                        "(c ^ 3'd1) == 4'd2", "c << 1 == 4'd2", "{en, x} == 2'd1", "{1{en}}",
                        "1'(en)")),
                    *(counter(value) for value in (
                        # A point of its own, wherever it stands.
                        "x ? c + 4'd1 : c", "c + (x ? 4'd1 : 4'd2)", "{c[2:0], x ? en : x}", "{2{x ? 2'd1 : 2'd2}}",
                        "c << (x ? 1 : 2)", "~(x ? c : 4'd1)", "4'(x ? en : x)",
                        # An effect, or a value that no condition shows.
                        "c + $random", "$random - c", "{c[2:0], 1'($random)}", "c + (x = en)", "c + c++", "-(c++)",
                        "c + clk", "clk - c", "{c[2:0], clk}", "~clk",
                        # X, written or made from known values: the proof has two states.
                        "c + 4'bx", "c - 4'b1z00", "'x", "'z", "{c[2:0], 1'bx}", "c / 4'd2", "c % 4'd2", "c ** 2",
                        "c + c[4]", "c + c[x]", "c[4:1]", "c[x+:2]", "c === 4'd1", "c !== 4'd1", "c ==? 4'd1",
                        # Not needed so far.
                        "c[0+:2]", "$signed(c)", "{<<{c}}", "en inside {1'b1}", "c + real'(c)",
                        "4'(real'(c))")),
                    *(counter("c").replace("if (en) c <= c;", update) for update in (
                        "case (c + 4'd1) 4'd3: c <= c; endcase", "case (c) 4'd1 + 4'd2: c <= c; endcase",
                        "c += 4'd1;", "c++;", "c = c + 4'd1;", "{c, x} <= {x, c};",
                        "c[1:0] <= c[3:2];"))):
                with self.subTest(text=text):
                    dut.write_text(text, encoding="utf-8")
                    self.invoke(dut, ok=False)

    # Typed, typed by its value, two-state, from an expression, and signed where no condition compares it.
    LOCALPARAMS = ("localparam logic [3:0] ZERO = 4'd0; localparam LAST = 4'b0011; localparam bit HIGH = 1;"
                   " localparam B = 0; localparam int S = 3 - 2;")

    def test_localparams(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            dut.write_text(constants(), encoding="utf-8")
            plain = self.invoke(dut)
            dut.write_text(constants(self.LOCALPARAMS, **NAMED), encoding="utf-8")
            self.assertEqual(self.invoke(dut), plain)  # A name stands for its value.
            for last in ("LAST = 3", "int unsigned LAST = 3", "integer LAST = 3"):
                with self.subTest(last=last):
                    dut.write_text(constants(f"localparam {last};", last="LAST"), encoding="utf-8")
                    self.assertEqual(self.invoke(dut), plain)
            for initial in ("0", "'0", "'1", "4'sd5", "ZERO"):
                with self.subTest(initial=initial):
                    dut.write_text(constants(self.LOCALPARAMS, initial=initial), encoding="utf-8")
                    self.assertEqual(self.invoke(dut), plain)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_localparam_counts(self):
        rng = random.Random(20261225)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "m.sv").write_text(constants(self.LOCALPARAMS, **NAMED), encoding="utf-8")
            hits = self.compare_counts(root, self.invoke(root / "m.sv"), [rng.randrange(2) for _ in range(64)])
            self.assertGreater(min(count for name, count in hits.items() if not name.startswith("s7_")), 0)

    def test_unsupported_localparams(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            named = {"ZERO": "zero", "LAST": "last", "HIGH": "high", "B": "bit", "S": "step"}
            for declaration in (
                    # In a condition, only what a literal could stand for: known, unsigned and as wide.
                    "localparam LAST = 16;", "localparam LAST = -3;", "localparam LAST = 4'sd3;",
                    "localparam LAST = 3'd3;", "localparam LAST = 4'bx011;", "localparam LAST = 3.0;",
                    'localparam LAST = "a";', "localparam logic [3:0] ZERO = 4'd3;",
                    # On the right side and as an index, only a known integer, and one inside the range.
                    "localparam S = 4'bz;", "localparam S = 1.0;", "localparam B = 4;", "localparam B = -1;",
                    "localparam B = 1'bx;", "parameter LAST = 4'd3;", "parameter logic [3:0] LAST = 4'd3;"):
                name = next(n for n in named if f" {n} =" in declaration)
                with self.subTest(declaration=declaration):
                    dut.write_text(constants(declaration, **{named[name]: name}), encoding="utf-8")
                    self.invoke(dut, ok=declaration.startswith("parameter ") and extended_producer())
            dut.write_text(constants("localparam type T = logic;"), encoding="utf-8")
            self.invoke(dut, ok=False)
            for initial in ("4'bx", "'z", "$random", "4'd1 / 4'd0", "1.0"):
                with self.subTest(initial=initial):
                    dut.write_text(constants(initial=initial), encoding="utf-8")
                    self.invoke(dut, ok=False)

    def test_enums(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            dut.write_text(states(**PLAIN), encoding="utf-8")
            plain = self.invoke(dut)
            for declaration in (STATES, "typedef enum logic [1:0] {IDLE = 0, RUN_ = 2'd1, DONE = RUN_ + 1} state_t;",
                                "localparam logic [1:0] ONE = 1; typedef enum logic [1:0] {IDLE, RUN_ = ONE, DONE} state_t;",
                                "typedef logic [1:0] base_t; typedef enum base_t {IDLE, RUN_, DONE} state_t;",
                                "typedef enum logic [1:0] {OTHER = 3, DONE = 2, RUN_ = 1, IDLE = 0} state_t;",
                                # Without a type of their own the names have 32 bits, as numbers without a size.
                                "typedef enum {IDLE, RUN_, DONE} names_t; typedef logic [1:0] state_t;"):
                with self.subTest(declaration=declaration):
                    dut.write_text(states(declaration, **ENUM), encoding="utf-8")
                    self.assertEqual(self.invoke(dut), plain)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_enum_counts(self):
        rng = random.Random(20261228)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "m.sv").write_text(states(STATES, **ENUM), encoding="utf-8")
            rows = self.invoke(root / "m.sv")
            for drive in ([1] * 40, [rng.randrange(2) for _ in range(64)]):
                with self.subTest(drive=drive):
                    s, taken = 0, {"0": 0, "1": 0, "default": 0}
                    for en in drive:
                        taken[{0: "0", 1: "1"}.get(s, "default")] += 1
                        s = (en, 2, 0)[s]
                    hits = self.compare_counts(root, rows, drive)
                    self.assertEqual({p["arm"]: hits[p["id"]] for p in rows if p["line"] == 4 and p["arm"] in taken}, taken)
                    self.assertGreater(min(taken.values()), 0)
                    for line in (5, 6):
                        self.assertGreater(min(hits[p["id"]] for p in rows if p["line"] == line and p["arm"]), 0)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM に生成器と同じ版を指定")
    def test_enum_declared_bounds(self):
        # kirimasim #406: before 0.7.5 the simulator numbered every enum down to zero.
        version = subprocess.check_output([os.environ["KIRIMASIM"], "--version"], text=True, timeout=30)
        match = re.search(r"kirimasim (\d+)\.(\d+)\.(\d+)", version)
        self.assertIsNotNone(match, version)
        declared = tuple(map(int, match.groups())) >= (0, 7, 5)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bounds, index in (("[0:1]", 0), ("[2:1]", 2), ("[1:0]", 0)):
                with self.subTest(bounds):
                    source = states(STATES.replace("[1:0]", bounds), **ENUM)
                    (root / "m.sv").write_text(source.replace("s[0]", f"s[{index}]"))
                    rows = self.invoke(root / "m.sv", ok=declared or bounds == "[1:0]")
                    if rows is None:
                        continue
                    # At the first two edges s is 00, 01. The third samples 10.
                    for length in (2, 3):
                        hits = self.compare_counts(root, rows, [1] * length)
                        self.assertEqual(hits["s6_5_true"], int(bounds == "[1:0]" or length == 3))

    def test_unsupported_enums(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for declaration in (
                    # Not an unsigned four-state value of the width that is compared.
                    "typedef enum {IDLE, RUN_, DONE} state_t;", "typedef enum bit [1:0] {IDLE, RUN_, DONE} state_t;",
                    "typedef enum integer {IDLE, RUN_, DONE} state_t;", "typedef enum logic signed [1:0] {IDLE, RUN_, DONE = -1} state_t;",
                    # A name for X.
                    "typedef enum logic [1:0] {IDLE, RUN_, DONE = 2'b1x} state_t;", "typedef enum logic [1:0] {IDLE = 'x, RUN_ = 1, DONE} state_t;",
                    # s[0] is outside the declared range even with the new enumeration bounds.
                    "typedef enum logic [2:1] {IDLE, RUN_, DONE} state_t;",
                    "typedef struct packed {logic a, b;} state_t; localparam state_t IDLE = 0, RUN_ = 1, DONE = 2;"):
                with self.subTest(declaration=declaration):
                    dut.write_text(states(declaration, **ENUM), encoding="utf-8")
                    self.invoke(dut, ok=False)
            for old, new in (("IDLE && s[0]", "IDLE && s[2]"), ("IDLE && s[0]", "IDLE && s.next() == DONE"),
                             ("IDLE && s[0]", "IDLE && state_t'(en) == s"), ("x <= RUN_ == s", "x <= s.next() == DONE"),
                             ("IDLE && s[0]", "IDLE && s == 3'd1"), ("s <= DONE;", "s[1] <= en;")):
                with self.subTest(new=new):
                    text = states(STATES, **ENUM)
                    self.assertEqual(text.count(old), 1, old)
                    dut.write_text(text.replace(old, new), encoding="utf-8")
                    self.invoke(dut, ok=False)
            # Read as a whole, without a constant that is refused for its own type.
            for kind, ok in (("logic [1:0]", True), ("enum logic [1:0] {A, B}", True), ("logic signed [1:0]", False),
                             ("enum logic signed [1:0] {A, B}", False), ("struct packed {logic a, b;}", False),
                             ("bit [1:0]", False), ("enum bit [1:0] {A, B}", False)):
                with self.subTest(kind=kind):
                    dut.write_text(wired(f"typedef {kind} v_t; v_t v; assign v = v_t'(c[1:0]);", "v == c[3:2]"), encoding="utf-8")
                    self.invoke(dut, ok=ok)
            # A testbench needs a variable of the same type to drive an enum port.
            for ports, ok in (("input logic clk, en", True), ("input logic clk, en, output state_t o", True),
                              ("input logic clk, en, input state_t i", extended_producer()),
                              ("input logic clk, en, input enum logic [1:0] {A, B} i", False)):
                with self.subTest(ports=ports):
                    dut.write_text(states(ports=ports, before=STATES + "\n", **ENUM), encoding="utf-8")
                    self.invoke(dut, ok=ok)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_assigns(self):
        self.check_wired(ASSIGNS)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_declared_wires_and_default_parameters(self):
        if not extended_producer():
            self.skipTest("unr-targets 0.2 以降")
        self.check_wired((
            ("wire w = en ? c[1] : c[0];", "w", lambda c, x, en: c >> 1 & 1 if en else c & 1),
            ("wire w = c[0], v = w ^ en;", "v", lambda c, x, en: c & 1 ^ en),
            ("wire [3:0] v = c; wire w; assign w = v == 4'd6;", "w", lambda c, x, en: c == 6),
            ("parameter logic [3:0] MASK = 4'd3; wire w = c[3];", "(c & MASK) == MASK && w",
             lambda c, x, en: c & 11 == 11),
            ("parameter N = 2;", "c[N]", lambda c, x, en: c >> 2 & 1),
            ("", "~c == 4'd1", lambda c, x, en: c == 14),
            ("", "((c ^ 4'd5) | 4'd8) == 4'd10", lambda c, x, en: (c ^ 5) | 8 == 10),
            ("", "c[1:0] & c[3:2]", lambda c, x, en: c & (c >> 2)),
        ))

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_toggle_counts(self):
        # C07: compare every internal bit with the measured point and an independent counter.
        if not extended_producer():
            self.skipTest("unr-targets 0.2 以降")
        rng = random.Random(20261230)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dut = root / "m.sv"
            for bounds in ("2:0", "0:2", "5:3"):
                dut.write_text(f"""module m(input logic clk, en);
  logic [{bounds}] q = 3'd0;
  always_ff @(posedge clk) begin
    if (en) q <= q + 1;
    case (q)
      3'd2: if (!en) q <= '1;
      3'd5: q <= q - 3'd2;
      default: ;
    endcase
  end
endmodule
""", encoding="utf-8")
                rows = self.invoke(dut, toggle=True)
                self.assertEqual(len(rows), 6)
                for drive in ([1] * 16, [0] * 8, [rng.randrange(2) for _ in range(128)]):
                    with self.subTest(bounds=bounds, drive=drive):
                        q = 0
                        expected = {f"{arm}@{bit}": 0 for bit in range(3) for arm in ("rise", "fall")}
                        for en in drive:
                            after = 7 if q == 2 and not en else 3 if q == 5 else (q + en) % 8
                            for bit in range(3):
                                if (after ^ q) & (1 << bit):
                                    direction = "rise" if after & (1 << bit) else "fall"
                                    expected[f"{direction}@{bit}"] += 1
                            q = after
                        hits = self.compare_counts(root, rows, drive)
                        self.assertEqual(self.arms(rows, hits), expected)
                        if len(drive) == 128:
                            self.assertTrue(all(expected.values()))

    def test_extended_expressions(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for text in (wired("wire w = en;"), design("if (~2'd1) x <= en;"),
                         *(counter("c", cond) for cond in ("(c ^ 4'd1) == 4'd2", "~c == 4'd1",
                                                         "(c & 4'd3) == 4'd3"))):
                with self.subTest(text=text):
                    dut.write_text(text)
                    self.invoke(dut, ok=extended_producer())

    def test_refuse_unsafe_drivers_and_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for decl in ("wire w = clk;", "wire w = $random;", "wire w = c[4];", "wire w = 1'bx;",
                         "wire #1 w = en;", "wire (weak1, strong0) w = en;", "wand w = en;",
                         "wire w = x; assign w = en;", "wire w = a; wire a; assign a = w ^ en;",
                         "wire w = v; logic v; always_comb v = w ^ en;", "logic w = en;",
                         "parameter P = 'x; wire w = en;", "parameter P = 1.0; wire w = en;",
                         "parameter P = 65'd0; wire w = en;", 'parameter P = "ok"; wire w = en;'):
                with self.subTest(decl=decl):
                    dut.write_text(wired(decl))
                    self.invoke(dut, ok=False)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_combinational_blocks(self):
        # The simulator counts the statements of the block, but not once per clock. They have no target.
        self.check_wired(COMBS, untargeted=2)

    def check_wired(self, examples, untargeted=None):
        rng = random.Random(20261226)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for declaration, condition, value in examples:
                (root / "m.sv").write_text(wired(declaration, condition), encoding="utf-8")
                rows = self.invoke(root / "m.sv")  # No row for the assignment, nor for the arms of its ?:.
                self.assertEqual({row["line"] for row in rows}, {4, 5})
                for drive in ([1] * 40, [rng.randrange(2) for _ in range(64)]):
                    with self.subTest(declaration=declaration, drive=drive):
                        c, x, taken = 0, 0, 0
                        for en in drive:
                            now = bool(value(c, x, en))
                            taken += now
                            c, x = (c + en) % 16, en if now else x
                        self.assertIn(taken, range(1, len(drive)))
                        hits = self.compare_counts(root, rows, drive, untargeted)
                        self.assertEqual({p["arm"]: hits[p["id"]] for p in rows if p["line"] == 4 and p["arm"]},
                                         {"true": taken, "false": len(drive) - taken})

    def test_unsupported_combinational_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for block, ok in (
                    ("always_comb begin w = x; if (en) w = c[0]; end", True),
                    # A path that keeps the old value makes a latch.
                    ("always_comb begin if (en) w = c[0]; end", False), ("always_comb if (en) w = x; else if (x) w = en;", False),
                    ("always_comb if (en) begin end else w = x;", False), ("always_comb begin end", True),
                    ("always_comb case (x) 0: w = en; 1: ; default: w = x; endcase", False),
                    ("always_comb case (x) 0: w = en; 1: w = x; default: ; endcase", False),
                    ("always_comb case (x) 0: w = en; 1: w = x; default: w = x; endcase", True),
                    # Without a default, X keeps the old value even when every known value has an item.
                    ("always_comb case (x) 0: w = en; 1: w = x; endcase", False),
                    ("always_comb begin w = x; case (x) 0: w = en; endcase end", True),
                    # The block does not run again when only a signal that it assigns changes.
                    ("always_comb begin v = w; w = en; end", False), ("always_comb begin w = en; v = w; end", True),
                    ("always_comb begin if (w) v = en; else v = x; w = en; end", False), ("always_comb w = w & en;", False),
                    ("always_comb begin if (en) w = x; else v = w; w = en; v = en; end", False),
                    ("always_comb begin case (w) 0: v = en; default: v = x; endcase w = en; end", False),
                    # A loop, also one that a checker simplifies away while the simulator keeps X.
                    ("wire a; assign a = w; always_comb w = a ^ a ^ en;", False), ("wire a; assign a = x; always_comb w = a ^ a ^ en;", True),
                    ("wire a, b; assign a = b ^ b ^ en; assign b = a;", False), ("wire a; assign a = a ^ a ^ en;", False), ("wire a, b; assign a = b ^ b ^ en; assign b = x;", True),
                    ("always_comb w = v & en; always_comb v = w | en;", False), ("always_comb w = v & en; always_comb v = x | en;", True),
                    ("wire a; assign a = w; always_comb if (a) w = en; else w = en;", False), ("wire a; assign a = w; always_comb case (a) 0: w = en; default: w = en; endcase", False),
                    ("wire a; assign a = w; always_comb case (en) a: w = en; default: w = en; endcase", False),
                    ("wire a; assign a = w; always_comb begin v = a; w = v ^ v ^ en; end", False), ("wire a; assign a = w; always_comb begin w = en; v = a; end", True),
                    ("wire a; assign a = w; always_comb begin v = en; if (en) v = a; w = v; end", False), ("wire a; assign a = w; always_comb begin v = a; if (en) begin if (x) v = en; end w = v; end", False),
                    ("wire a; assign a = w; always_comb begin if (en) begin if (a) v = x; else v = en; end else v = 0; w = v; end", False),
                    # Another process, an input or an initial value.
                    ("always_comb w = en; always_ff @(posedge clk) w <= x;", False), ("always_comb w = en; assign w = x;", False),
                    ("always_comb w = en; always_comb w = x;", False), ("assign w = x; always_comb w = en;", False),
                    ("always_comb en = x;", False), ("logic i = 1'b0; always_comb i = en;", False), ("logic i; always_comb i = en;", True),
                    ("always_comb x = en;", False),
                    # Another kind of statement or assignment.
                    ("always_comb w <= en;", False), ("always_comb begin w = en; w |= x; end", False), ("always_comb w = #1 en;", False),
                    ("always_comb begin : named w = en; end", False), ("always_comb begin logic i; i = en; w = i; end", False),
                    ("always_comb begin v = 0; for (int i = 0; i < 2; i++) v = en; end", False), ("always_comb {w, v} = c[1:0];", False),
                    ("always_comb begin w = en; $display(w); end", False), ("always_comb begin w = en; assert (w); end", False),
                    ("logic [1:0] i; always_comb i[0] = en;", False), ("logic [1:0] i; always_comb i = en;", True),
                    ("always_comb unique case (x) 0: w = en; default: w = x; endcase", False), ("always_comb priority if (x) w = en; else w = x;", False),
                    ("always_comb casez (x) 1'b?: w = en; default: w = x; endcase", False), ("always_comb case (x) inside 0: w = en; default: w = x; endcase", False),
                    # The clock, an effect or X from known values, wherever the block reads it.
                    ("always_comb w = clk;", False), ("always_comb if (clk) w = en; else w = x;", False), ("always_comb case (clk) 0: w = en; default: w = x; endcase", False),
                    ("always_comb case (en) clk: w = en; default: w = x; endcase", False), ("always_comb case (en) 1'bx: w = en; default: w = x; endcase", False),
                    ("always_comb case (en) x: w = en; default: w = x; endcase", True),
                    ("always_comb if (c[x]) w = en; else w = x;", False), ("always_comb if ($random) w = en; else w = x;", False), ("always_comb if (c / 2) w = en; else w = x;", False),
                    # Other blocks: always @* does not run at time zero, always_latch is for what is refused above.
                    ("always @(*) w = en;", False), ("always @* w = en;", False), ("always_latch if (en) w = x;", False), ("initial w = en;", False)):
                with self.subTest(block=block):
                    dut.write_text(wired(f"logic w, v; {block}", "c == 1"), encoding="utf-8")
                    self.invoke(dut, ok=ok)

    def test_unsupported_assigns(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for declaration in (
                    # The clock, an effect or X in the value, also under ?:.
                    "wire w; assign w = clk;", "wire w; assign w = x ? clk : en;", "wire w; assign w = clk ? en : x;",
                    "wire w; assign w = $random;", "wire w; assign w = 1'bx;", "wire w; assign w = c[x];",
                    "wire w; assign w = c / 4'd2;", "wire w; assign w = x ? c[4] : en;", "wire w; assign w = x ? en : c[4];", "wire w; assign w = 1'bx ? x : en;",
                    # Drivers that make another value than the right side, or the value of an input.
                    "wire w; assign w = en; assign w = x;", "supply0 w; assign w = en;", "wand w; assign w = en;",
                    "wire w; assign (weak1, strong0) w = en;", "wire w; assign #1 w = en;",
                    "wire w; assign w = x; assign en = 1'b0;",
                    # Only a whole named signal.
                    "wire [1:0] w; assign w[0] = en;", "wire [1:0] w; assign w[1:0] = c[1:0];",
                    "wire w, v; assign {w, v} = c[1:0];", "logic w = 1'b0; assign w = en;",
                    "logic w; assign w = en; always_ff @(posedge clk) w <= x;"):
                with self.subTest(declaration=declaration):
                    dut.write_text(wired(declaration, "w == w"), encoding="utf-8")
                    self.invoke(dut, ok=False)
            # The simulator counts the arms of ?: in a statement, whatever the module assigns.
            dut.write_text(wired("wire w; assign w = en ? x : c[0];").replace("x <= en", "x <= en ? x : w"),
                           encoding="utf-8")
            self.invoke(dut, ok=False)

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_conditions(self):
        rng = random.Random(20261227)
        # The bits keep their numbers in an ascending range and in one that does not start at zero.
        ranges = ((wired("logic [0:3] v; assign v = c;", "v[0:1] == 1"), "(v[0:1] == 2'd1)", lambda c, x: c >> 2 == 1),
                  (wired("wire [7:4] v; assign v = c;", "v[5:4] < 2"), "(v[5:4] < 2'd2)", lambda c, x: c % 4 < 2),
                  (wired("wire [39:0] v; assign v = c;", "v == 3"), "(v == 40'd3)", lambda c, x: c == 3))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for text, written, value in (*((wired("", c), w, v) for c, w, v in CONDITIONS), *ranges):
                (root / "m.sv").write_text(text, encoding="utf-8")
                rows = self.invoke(root / "m.sv")
                arms = {p["arm"]: p for p in rows if p["line"] == 4 and p["arm"]}
                self.assertEqual({arm: p["condition"] for arm, p in arms.items()},
                                 {"true": f"(1'b1) && ({written})", "false": f"(1'b1) && !({written})"})
                for drive in ([1] * 40, [rng.randrange(2) for _ in range(64)]):
                    with self.subTest(condition=written, drive=drive):
                        c, x, taken = 0, 0, 0
                        for en in drive:
                            now = bool(value(c, x))
                            taken += now
                            c, x = (c + en) % 16, en if now else x
                        self.assertIn(taken, range(1, len(drive)))
                        hits = self.compare_counts(root, rows, drive)
                        self.assertEqual({arm: hits[p["id"]] for arm, p in arms.items()},
                                         {"true": taken, "false": len(drive) - taken})

    @unittest.skipUnless(os.environ.get("KIRIMASIM"), "KIRIMASIM にシミュレータを指定")
    def test_case_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "m.sv").write_text(counter("c + 1").replace(
                "if (c == 4'd3) x <= en;", "case (c[3:1]) 0: x <= en; 3'd2: x <= en; 7: x <= en; 32'd6: x <= en; endcase"),
                encoding="utf-8")
            rows = self.invoke(root / "m.sv")
            arms = {p["arm"]: p for p in rows if p["line"] == 4 and p["arm"]}
            self.assertEqual([arms[str(i)]["condition"] for i in range(4)],
                             [f"(1'b1) && (c[3:1] == 3'd{value})" for value in (0, 2, 7, 6)])
            hits = self.compare_counts(root, rows, [1] * 37)
            before = [i % 16 // 2 for i in range(37)]
            taken = [before.count(value) for value in (0, 2, 7, 6)]
            self.assertEqual([hits[arms[arm]["id"]] for arm in ("0", "1", "2", "3", "default")], [*taken, 37 - sum(taken)])

    def test_unsupported_conditions(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            for condition in (
                    # A number that does not fit, or one with a size of its own.
                    "c < 16", "c == 16", "c[3:2] != 4", "c > -1", "c < 5'd9", "c == 3'd1", "c[3:2] == 3'd1", "&c == 2'd1",
                    "c[1:0] < c", "c == 4'sd3", "c < 4'sd3", "c == 4'bx", "c == 'x", "c != 32'bx", "c == 1.0",
                    # The context widens these operators, and ~en == 0 inverts 32 bits.
                    "~en == 0", "~x != 1", "~en == '0 + 1", "0 == ~(en & x)", "(en & x) == 0", "(en | x) != 1",
                    # Not one state, not one value, or not known.
                    "clk < x", "&clk", "c[4:3] == 2'd1", "c[x]", "c[0+:2] == 2'd1", "c === 4'd1", "c < c + 4'd1",
                    "-c == 4'd1", "&(c + 4'd1)", "$signed(c) < 0", "(c & 3'd3) == 4'd3", "(c & 4'd3) == 3",
                    "(c | 4'bx) == 4'd3", "~c == 0", "(c & 4'd1) == 5'd1", "(~c ^ 4'sd1) == 4'd1"):
                with self.subTest(condition=condition):
                    dut.write_text(counter("c", condition), encoding="utf-8")
                    self.invoke(dut, ok=False)
            dut.write_text(wired("localparam N = -1; wire [39:0] v; assign v = c;", "v == N"), encoding="utf-8")
            self.invoke(dut, ok=False)
            dut.write_text(counter("c").replace("if (c == 4'd3) x <= en;", "case (c) '0: x <= en; '1: x <= x; endcase"),
                           encoding="utf-8")
            self.assertEqual([p["condition"] for p in self.invoke(dut) if p["line"] == 4 and p["arm"] in ("0", "1")],
                             ["(1'b1) && (c == 4'd0)", "(1'b1) && (c == 4'd15)"])
            for case in ("case (c) 16: x <= en; endcase", "case (c) 1: x <= en; 4'd1: x <= x; endcase",
                         "case (c) '0: x <= en; 0: x <= x; endcase", "case (c) 1: x <= en; 5'd2: x <= x; endcase",
                         "case (~en) 0: x <= en; endcase", "case (~en) 1'b1: x <= en; 0: x <= x; endcase",
                         "case (c) c[3:0]: x <= en; endcase", "case (1) en: x <= en; endcase", "case (c) 'x: x <= en; endcase",
                         # Beside a number of 32 bits, '1 is 32 ones, which c never equals.
                         "case (c) 0: x <= en; '1: x <= x; endcase"):
                with self.subTest(case=case):
                    dut.write_text(counter("c").replace("if (c == 4'd3) x <= en;", case), encoding="utf-8")
                    self.invoke(dut, ok=False)

    @staticmethod
    def arms(rows, counts):
        return {p["arm"]: counts[p["id"]] for p in rows if p["arm"]}

    def compare_counts(self, root, rows, drive, untargeted=None):
        counts, hits = self.measure(root, rows, drive, untargeted)
        self.assertEqual(hits, counts)
        return hits

    def measure(self, root, rows, drive, untargeted=None):
        """The simulator's counts of the DUT and the matches of the generated conditions, by target.

        The points on the line ``untargeted`` are counted but have no target."""
        toggles = all(row["kind"] == "toggle" for row in rows)
        kinds = "toggle" if toggles else "line,branch"
        stimulus = "\n".join(f"    en = {bit}; #5 clk = 1; #5 clk = 0;" for bit in drive)
        (root / "tb.sv").write_text(f"""module tb;
  logic clk, en;
  m dut(.clk(clk), .en(en));
  initial begin
    clk = 0;
{stimulus}
    $finish;
  end
endmodule
""", encoding="utf-8")
        covers = [f'{r["id"]}: cover property (@(posedge clk) {r["condition"]});' for r in rows]
        original = (root / "m.sv").read_text(encoding="utf-8")
        monitored = original.replace("endmodule", "\n".join(covers) + "\nendmodule")
        for name, content in (("base", original), ("check", monitored)):
            (root / f"{name}.sv").write_text(content, encoding="utf-8")
            run = subprocess.run([os.environ["KIRIMASIM"], "--state=4", "--top=tb",
                                  f"--code-coverage={kinds}", f"--coverage={name}.json",
                                  f"{name}.sv", "tb.sv"], cwd=root, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
        measured = json.loads((root / "base.json").read_bytes())["code"]["points"]
        counts = {(*p["source"][1:], p["kind"], p["ordinal"], p["arm"]): p["count"]
                  for p in measured if p["instance"] == "tb.dut"}
        if toggles:
            # No targets for the input ports in the module's header.
            counts = {key: count for key, count in counts.items() if key[0] != 1}
        else:
            # The event control is entered at time zero and re-entered after each edge.
            self.assertEqual(counts.pop((3, 13, "line", 0, "")), len(drive) + 1)
        if untargeted is not None:
            self.assertTrue([counts.pop(key) for key in list(counts) if key[0] == untargeted])
        seen = json.loads((root / "check.json").read_bytes())["directives"]
        hits = {p["name"].removeprefix("tb.dut."): p["successes"] for p in seen}
        ids = {(r["line"], r["column"], r["kind"], r["ordinal"], r["arm"]): r["id"] for r in rows}
        self.assertEqual(set(ids), set(counts))
        self.assertEqual(set(ids.values()), set(hits))
        return {ids[key]: count for key, count in counts.items()}, hits

    def test_unsupported_never_writes_a_partial_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            dut = Path(tmp) / "m.sv"
            dut.write_text(design("x <= en;"), encoding="utf-8")
            self.invoke(dut, top="other", ok=False)
            self.invoke(dut, clock="en", ok=False)
            for body in ("x = en;", "x <= #2 en;", "x <= clk;", "x <= 1'bx;", "if (en) x <= $random;",
                         "unique if (en) x <= en;", "repeat (2) x <= en;", "x <= ;",
                         "casez (en) 1'b?: x <= en; endcase",
                         "case (en) 1'b1: x <= en; 1'd1: x <= !en; endcase",
                         "case (en) 1'b1, 1'b0: x <= en; endcase",
                         # Bitwise operators require equal widths and unsigned values.
                         "if (en ~^ x) x <= en;", "if (-en) x <= en;", "if (en + x) x <= en;",
                         "if (en & 1) x <= en;", "if (en | 1'sb1) x <= en;", "if (en ^ 1'bx) x <= en;",
                         "if (~1'bx) x <= en;", "if (~1'sb1) x <= en;", "if (~0) x <= en;",
                         "if (en & clk) x <= en;", "if (~clk) x <= en;",
                         "if (en & 2'd1) x <= en;", "if (2'd1 | en) x <= en;", "if (en ^ 2'd1) x <= en;",
                         "if (~en | 2'd1) x <= en;",
                         # The context widens these: ~en == 2'd1 compares 2'b11 or 2'b10, not one bit.
                         "if ((en & x) == 2'd1) x <= en;", "if (2'd1 != (en & x & en)) x <= en;",
                         "if ((en | x) == 2'd1) x <= en;", "if ((en ^ x) != 2'd1) x <= en;",
                         "if (~en == 2'd1) x <= en;", "if (2'd2 == ~(en | ~x)) x <= en;",
                         "case (en & x) 2'd1: x <= en; endcase", "case (~en) 2'd2: x <= en; endcase",
                         "case (en ^ x) 1'b0: x <= en; 2'd1: x <= en; endcase"):
                with self.subTest(body=body):
                    dut.write_text(design(body), encoding="utf-8")
                    self.invoke(dut, ok=False)
            for width, condition in itertools.product((2, 8), ("a & b", "a | b", "a ^ b", "~a", "~(a == b) & a")):
                with self.subTest(width=width, condition=condition):
                    dut.write_text(f"""module m(input logic clk, input logic [{width - 1}:0] a, b);
  logic x = 1'b0;
  always_ff @(posedge clk) begin
    x <= 1'b0;
    if ({condition}) x <= 1'b1;
  end
endmodule
""", encoding="utf-8")
                    self.invoke(dut, ok=extended_producer() and condition != "~(a == b) & a")
