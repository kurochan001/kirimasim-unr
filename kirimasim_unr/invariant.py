"""Read a checked certificate and evaluate its invariant (U2a section 3, U2c).

A certificate (``prop_N.btor2.cert.aig``) is an AIGER witness circuit. Its
symbol table maps each of its inputs and latches to a literal of the
bit-level model (``i0 = 4``); its bad output, over those, is the negation of
the invariant. The bit-level model has no symbol table, so its literals get
their names from the Btor2 model: the inputs and the latches are taken to be
the Btor2 inputs and states in order, each least significant bit first. That
is InFormal's bit-blasting order, which this display has to trust until the
fork writes the symbols (request F7).

The display is for review only. PR-02 and U2c evaluate the AIGER circuit
itself. A derived candidate still has to pass native induction on the RTL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .certificates import Btor2Model

LIMIT = 600  # Characters of one expression; longer ones end with "…".
CUT = -1     # Stands for the rest of an AND tree too large to show.
NOTE = ("証明書の bad（不変条件の否定）を RTL の名前で書いたものです。モデルのビットと名前の対応は、"
        "Btor2 の input・state の順で各ビットは下位から、という InFormal のビット展開の順序を信頼しています"
        "（フォークへの要求 F7）。判定には使わない、レビュー用の表示です")


class AigerError(ValueError):
    pass


@dataclass
class Aiger:
    max_var: int
    inputs: list[int]
    latches: list[tuple[int, int]]   # (literal, next)
    outputs: list[int]
    bad: list[int]
    constraints: list[int]
    ands: dict[int, tuple[int, int]] = field(default_factory=dict)
    symbols: dict[str, int] = field(default_factory=dict)  # "i0" -> literal of the model.


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    value, shift = 0, 0
    while True:
        if pos >= len(data):
            raise AigerError("AND の符号化が途中で終わっています")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7
        if shift > 63:
            raise AigerError("AND の符号化が長すぎます")


def read_aiger(data: bytes) -> Aiger:
    """Binary (``aig``) or ASCII (``aag``) AIGER 1.9, with the symbol table."""
    end = data.find(b"\n")
    if end < 0:
        raise AigerError("見出しがありません")
    head = data[:end].decode("ascii", "replace").split()
    if not head or head[0] not in ("aig", "aag") or len(head) < 6:
        raise AigerError(f"見出し {' '.join(head)!r} が AIGER ではありません")
    try:
        numbers = [int(x) for x in head[1:]] + [0] * 4
    except ValueError as error:
        raise AigerError(f"見出しの数を読めません（{error}）") from None
    m, i, l, o, a, b, c = numbers[:7]
    binary = head[0] == "aig"
    pos = end + 1

    def line(want: int = 1) -> list[int]:
        nonlocal pos
        stop = data.find(b"\n", pos)
        if stop < 0:
            raise AigerError("行が途中で終わっています")
        text = data[pos:stop].decode("ascii", "replace").split()
        pos = stop + 1
        try:
            numbers = [int(x) for x in text]
        except ValueError:
            raise AigerError(f"数でない行 {' '.join(text)!r} があります") from None
        if not numbers or (not binary and len(numbers) < want):
            raise AigerError("数の足りない行があります")
        return numbers

    inputs = [2 * (k + 1) for k in range(i)] if binary else [line()[0] for _ in range(i)]
    latches = []
    for k in range(l):
        fields = line(2)
        if binary:
            latches.append((2 * (i + k + 1), fields[0]))
        else:
            latches.append((fields[0], fields[1]))  # line(2) guarantees both.
    outputs = [line()[0] for _ in range(o)]
    bad = [line()[0] for _ in range(b)]
    constraints = [line()[0] for _ in range(c)]
    ands: dict[int, tuple[int, int]] = {}
    for k in range(a):
        if binary:
            lhs = 2 * (i + l + k + 1)
            d0, pos = _varint(data, pos)
            d1, pos = _varint(data, pos)
            rhs0 = lhs - d0
            ands[lhs] = (rhs0, rhs0 - d1)
        else:
            fields = line(3)
            ands[fields[0]] = (fields[1], fields[2])
    symbols: dict[str, int] = {}
    for raw in data[pos:].split(b"\n"):
        text = raw.decode("utf-8", "replace")
        if text == "c":
            break
        key, sep, value = text.partition("=")
        key = key.strip()
        if sep and key[:1] in ("i", "l") and key[1:].isdigit():
            try:
                symbols[key] = int(value.strip())
            except ValueError:
                continue
    if any(lit > 2 * m + 1 for lit in [*outputs, *bad, *constraints]):
        raise AigerError("出力のリテラルが最大の変数を超えています")
    return Aiger(m, inputs, latches, outputs, bad, constraints, ands, symbols)


@dataclass
class Certificate:
    """A checked certificate and its bit-level model, with the Btor2 names put on the model's bits."""

    model: Aiger
    cert: Aiger
    bits: dict[int, tuple[str, int]]    # Model input or latch variable -> (Btor2 name without the top, bit).
    widths: dict[str, int]               # Btor2 name without the top -> width.
    links: dict[int, int | None]         # Certificate input or latch variable -> model literal (None: none).

    def bit_name(self, var: int) -> str:
        name, bit = self.bits[var]
        return name if self.widths[name] == 1 else f"{name}[{bit}]"


def _short(name: str, top: str) -> str:
    return name[len(top) + 1:] if name.startswith(top + ".") else name


def load(model: Btor2Model, model_aig: Path, cert_aig: Path, top: str) -> Certificate | None:
    """Read a certificate and name its model's bits; None when the files cannot be read or do not fit."""
    try:
        base = read_aiger(model_aig.read_bytes())
        cert = read_aiger(cert_aig.read_bytes())
    except (OSError, AigerError, IndexError):
        return None
    widths: dict[str, int] = {}
    order: list[tuple[str, int]] = []
    for name, width in (*model.inputs, *model.states):
        short = _short(name, top)
        widths[short] = width
        order += [(short, bit) for bit in range(width)]
    variables = [*base.inputs, *(lit for lit, _ in base.latches)]
    if (len(base.inputs) != sum(width for _, width in model.inputs)
            or len(base.latches) != sum(width for _, width in model.states) or not cert.bad):
        return None
    links: dict[int, int | None] = {}
    for k, lit in enumerate(cert.inputs):
        links[lit] = cert.symbols.get(f"i{k}")
    for k, (lit, _) in enumerate(cert.latches):
        links[lit] = cert.symbols.get(f"l{k}")
    return Certificate(base, cert, dict(zip(variables, order)), widths, links)


def describe(certificate: Certificate) -> dict[str, Any]:
    """The certificate's bad output and constraints over RTL names."""
    cert = certificate.cert

    def model_name(literal: int | None) -> str | None:
        if literal is None:
            return None
        if literal in (0, 1):
            return "1" if literal else "0"
        if literal & ~1 not in certificate.bits:
            return None
        name = certificate.bit_name(literal & ~1)
        return f"!{name}" if literal & 1 else name

    leaves: dict[int, str] = {}
    for k, lit in enumerate(cert.inputs):
        leaves[lit] = model_name(certificate.links[lit]) or f"証明書の入力{k}"
    for k, (lit, _) in enumerate(cert.latches):
        leaves[lit] = model_name(certificate.links[lit]) or f"証明書のラッチ{k}"

    def conjuncts(literal: int) -> list[int]:
        """The leaves of the tree of plain ANDs under literal, left to right; a bounded walk."""
        parts, stack = [], [literal]
        while stack and len(parts) < 400:
            top_ = stack.pop()
            if top_ & 1 or top_ not in cert.ands or top_ in leaves:
                parts.append(top_)
            else:
                left, right = cert.ands[top_]
                stack += [right, left]
        return parts + ([CUT] if stack else [])

    def show(literal: int, budget: list[int], nested: bool = False) -> str:
        if budget[0] <= 0 or literal < 0:  # Out of budget, or CUT (or CUT ^ 1) from conjuncts.
            return "…"
        budget[0] -= 1
        if literal in (0, 1):
            return "1" if literal else "0"
        var, negated = literal & ~1, literal & 1
        if var in leaves:
            text = leaves[var]
            if negated:
                return text[1:] if text.startswith("!") else f"!{text}"
            return text
        if var not in cert.ands:
            return f"!n{var}" if negated else f"n{var}"
        parts = conjuncts(var)
        if negated and all(part & 1 for part in parts):
            # !(!a & !b) is a | b.
            text = " | ".join(show(part ^ 1, budget, True) for part in parts)
            return f"({text})" if nested else text
        text = " & ".join(show(part, budget, True) for part in parts)
        if negated:
            return f"!({text})"
        return f"({text})" if nested else text

    def expression(literal: int) -> str:
        text = show(literal, [200])
        return text if len(text) <= LIMIT else text[:LIMIT] + "…"

    return {"bad": expression(cert.bad[0]), "constraints": [expression(lit) for lit in cert.constraints],
            "note": NOTE}


def _and(a: str, b: str) -> str:
    if a == "0" or b == "0":
        return "0"
    return "1" if a == "1" and b == "1" else "x"


def _not(a: str) -> str:
    return {"0": "1", "1": "0"}.get(a, "x")


def _evaluate(aig: Aiger, literal: int, leaf, memo: dict[int, str]) -> str:
    """The value of literal in three values; leaf(var) gives inputs and latches. No recursion."""
    stack, entered = [literal & ~1], set()
    while stack:
        var = stack[-1]
        if var in memo:
            stack.pop()
            continue
        if var == 0:
            memo[0] = "0"
        elif var in aig.ands:
            left, right = aig.ands[var]
            waiting = [x & ~1 for x in (left, right) if x & ~1 not in memo]
            if waiting and var not in entered:
                entered.add(var)
                stack.extend(waiting)
                continue
            # A cycle (not AIGER) leaves a child unknown; it counts as X.
            values = [memo.get(x & ~1, "x") for x in (left, right)]
            values = [_not(v) if x & 1 else v for v, x in zip(values, (left, right))]
            memo[var] = _and(*values)
        else:
            memo[var] = leaf(var)
        stack.pop()
    value = memo[literal & ~1]
    return _not(value) if literal & 1 else value


def _support(aig: Aiger, literals: list[int]) -> set[int]:
    """The inputs and latches that literals depend on."""
    seen: set[int] = set()
    leaves: set[int] = set()
    stack = [lit & ~1 for lit in literals]
    while stack:
        var = stack.pop()
        if var in seen or var == 0:
            continue
        seen.add(var)
        if var in aig.ands:
            stack += [x & ~1 for x in aig.ands[var]]
        else:
            leaves.add(var)
    return leaves


def support(certificate: Certificate, *, require_links: bool = False) -> set[int]:
    """Model leaves used by either the assumptions or the invariant."""
    leaves = _support(certificate.cert, [certificate.cert.bad[0]])
    links = [link for v in leaves if (link := certificate.links.get(v)) is not None]
    if require_links and len(links) != len(leaves):
        raise ValueError("証明書の入力またはラッチにモデルとの対応がありません")
    return _support(certificate.model, [*certificate.model.constraints, *links])


def evaluate_sample(certificate: Certificate, sample: dict[int, str]) -> tuple[list[str], str]:
    """Evaluate the model's constraints and certificate's bad bit in 0, 1, X."""
    model_memo: dict[int, str] = {}

    def model_leaf(var: int) -> str:
        return sample.get(var, "x")

    def cert_leaf(var: int) -> str:
        link = certificate.links.get(var)
        return "x" if link is None else _evaluate(certificate.model, link, model_leaf, model_memo)

    constraints = [_evaluate(certificate.model, lit, model_leaf, model_memo) for lit in certificate.model.constraints]
    return constraints, _evaluate(certificate.cert, certificate.cert.bad[0], cert_leaf, {})
