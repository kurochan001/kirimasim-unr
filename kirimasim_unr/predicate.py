"""Build and compare scalar predicates for native induction (N2, U2c).

Only the documented scalar operators and simple state names are accepted.
This parser never rewrites the DUT, introduces assumptions or evaluates a
predicate. Native checks the three obligations on its own elaboration.
"""

from __future__ import annotations

import re
from itertools import product

from . import invariant

_TOKEN = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*|1'b[01]|&&|\|\||==|!=|[()!~&^|]")
_PRECEDENCE = {"||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6}
_RENDERED = {"|": "||", "&": "&&", "^": "!="}


def normalize(text: str, states: set[str] | None = None) -> str:
    """Parse a scalar expression, preserving precedence before normalizing operators."""
    if not isinstance(text, str) or "^~" in text or "~^" in text:
        raise ValueError("1ビットの状態の論理式を指定してください")
    tokens = []
    pos = 0
    while pos < len(text):
        if text[pos] in " \t\r\n":
            pos += 1
            continue
        match = _TOKEN.match(text, pos)
        if match is None:
            raise ValueError("式に未対応の文字または定数があります")
        tokens.append(match[0])
        pos = match.end()
    tokens.append("")
    index = atoms = 0

    def parse(minimum: int) -> str:
        nonlocal index, atoms
        atoms += 1
        if atoms > 256:
            raise ValueError("式が複雑すぎます")
        token = tokens[index]
        index += 1
        if token == "(":
            left = parse(1)
            if tokens[index] != ")":
                raise ValueError("閉じ括弧がありません")
            index += 1
        elif token in ("!", "~"):
            left = "!" + parse(7)
        elif token in ("1'b0", "1'b1"):
            left = token
        elif token and (token[0].isalpha() or token[0] == "_"):
            if states is not None and token not in states:
                raise ValueError(f"{token} は状態ではありません")
            left = token
        else:
            raise ValueError("1ビットの状態の論理式を指定してください")
        while (precedence := _PRECEDENCE.get(tokens[index], 0)) >= minimum:
            operator = tokens[index]
            index += 1
            right = parse(precedence + 1)
            left = f"({left} {_RENDERED.get(operator, operator)} {right})"
        return left

    result = parse(1)
    if tokens[index]:
        raise ValueError("式の末尾に余分な文字があります")
    return result


def _expression(states: list[str], values: list[bool]) -> str:
    """Factor a truth table by its first state bit, simplifying equal and constant branches."""
    if all(values):
        return "1'b1"
    if not any(values):
        return "1'b0"
    name, rest = states[0], states[1:]
    half = len(values) // 2
    low, high = _expression(rest, values[:half]), _expression(rest, values[half:])
    if low == high:
        return low
    if low == "1'b0":
        return name if high == "1'b1" else f"({name} && {high})"
    if high == "1'b0":
        return f"!{name}" if low == "1'b1" else f"(!{name} && {low})"
    if low == "1'b1":
        return f"(!{name} || {high})"
    if high == "1'b1":
        return f"({name} || {low})"
    return f"((!{name} && {low}) || ({name} && {high}))"


def from_certificate(certificate: invariant.Certificate | None) -> str:
    """Derive a candidate P(s) = forall u. constraints(s,u) -> !bad(s,u).

    Enumerate only bits in the cone of the certificate and constraints.
    These are current valuations, not paths. No induction property is
    presumed, even if the model's bit names were reconstructed correctly.
    """
    if certificate is None or len(certificate.cert.bad) != 1:
        raise ValueError("不変条件の証明書を1つの bad 出力として読めません")
    model = certificate.model
    support = invariant.support(certificate, require_links=True)
    states = [var for var, _ in model.latches if var in support]
    inputs = [var for var in model.inputs if var in support]
    variables = states + inputs
    if (set(variables) != support or len(variables) != len(support) or not support <= certificate.bits.keys()):
        raise ValueError("証明書の変数をモデルの入力と状態に対応付けられません")
    # Keep enumeration bounded even for a small cone inside a large model.
    if len(variables) > 10 or len(model.ands) + len(certificate.cert.ands) > 4096:
        raise ValueError("証明書の取り込みの上限（入力と状態の計10ビット、AND ゲート4096個）を超えます")
    names = [certificate.bit_name(var) for var in variables]
    if len(set(names)) != len(names) or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n) for n in names):
        raise ValueError("信号を単純な1ビットの名前に対応付けられません")

    values = []
    for state in product("01", repeat=len(states)):
        sample = dict(zip(states, state))
        holds = True
        for assignment in product("01", repeat=len(inputs)):
            sample.update(zip(inputs, assignment))
            constraints, bad = invariant.evaluate_sample(certificate, sample)
            if "x" in constraints or bad == "x":
                raise ValueError("制約または不変条件に値の分からないビットがあります")
            if "0" not in constraints and bad == "1":
                holds = False
        values.append(holds)
    expression = _expression(names[:len(states)], values)
    normalize(expression, set(names[:len(states)]))
    return expression
