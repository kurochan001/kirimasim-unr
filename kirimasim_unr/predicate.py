"""Compare an explicit N2 predicate with native's fully parenthesized rendering.

Only the documented scalar operators and simple state names are accepted.
This parser never rewrites the DUT, introduces assumptions or evaluates a
predicate. Native checks the three obligations on its own elaboration.
"""

from __future__ import annotations

import re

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
