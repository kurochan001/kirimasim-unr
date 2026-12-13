"""A small reader for the value change dump files of the verifier and the simulator.

Only what UNR needs: the variables of one scope, their widths, and the value
of each variable at a given time. Values are kept as bit strings of the
variable's width, most significant bit first, with the four-state letters
``0``, ``1``, ``x`` and ``z``.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

BITS = re.compile(r"[01xz]+")
RANGE = re.compile(r"\[(\d+)(?::(\d+))?\]")


class VcdError(Exception):
    """A file that is not the value change dump UNR expects."""


@dataclass(frozen=True)
class Var:
    code: str
    kind: str
    width: int
    name: str
    scope: tuple[str, ...]
    range: str = ""  # Such as [7:0] when it spans the whole width; the name is then the bare name.


@dataclass
class Vcd:
    timescale: str = ""
    comments: list[str] = field(default_factory=list)
    vars: list[Var] = field(default_factory=list)
    # Per identifier code: the times of its changes and the values after them.
    times: dict[str, list[int]] = field(default_factory=dict)
    values: dict[str, list[str]] = field(default_factory=dict)
    end_time: int = 0

    def scope_vars(self, scope: tuple[str, ...]) -> list[Var]:
        return [v for v in self.vars if v.scope == scope]

    def value_at(self, code: str, time: int) -> str | None:
        """The value after every change at or before ``time``; None before the first."""
        times = self.times.get(code, [])
        i = bisect.bisect_right(times, time)
        return self.values[code][i - 1] if i else None

    def value_before(self, code: str, time: int) -> str | None:
        """The value after every change strictly before ``time``."""
        times = self.times.get(code, [])
        i = bisect.bisect_left(times, time)
        return self.values[code][i - 1] if i else None

    def change_times(self, code: str) -> list[int]:
        return list(self.times.get(code, []))


def _extend(bits: str, width: int) -> str:
    """Left-extend a vector value as the VCD format does."""
    if len(bits) > width:
        raise VcdError(f"値 {bits} が幅 {width} を超えています")
    fill = bits[0] if bits[0] in "xz" else "0"
    return fill * (width - len(bits)) + bits


def parse(text: str) -> Vcd:
    """Read a whole dump. Raises VcdError on anything outside the plain format."""
    vcd = Vcd()
    tokens = text.split()
    scope: list[str] = []
    by_code: dict[str, Var] = {}
    i = 0
    n = len(tokens)

    def section(start: int) -> tuple[list[str], int]:
        j = start
        while j < n and tokens[j] != "$end":
            j += 1
        if j == n:
            raise VcdError(f"{tokens[start - 1]} が $end で終わっていません")
        return tokens[start:j], j + 1

    while i < n:
        token = tokens[i]
        if token == "$enddefinitions":
            _, i = section(i + 1)
            break
        if token in ("$date", "$version"):
            _, i = section(i + 1)
        elif token == "$comment":
            body, i = section(i + 1)
            vcd.comments.append(" ".join(body))
        elif token == "$timescale":
            body, i = section(i + 1)
            vcd.timescale = "".join(body)
        elif token == "$scope":
            body, i = section(i + 1)
            if len(body) != 2:
                raise VcdError(f"$scope の書き方が違います: {' '.join(body)}")
            scope.append(body[1])
        elif token == "$upscope":
            _, i = section(i + 1)
            if not scope:
                raise VcdError("$upscope が多すぎます")
            scope.pop()
        elif token == "$var":
            body, i = section(i + 1)
            if len(body) not in (4, 5):
                raise VcdError(f"$var の書き方が違います: {' '.join(body)}")
            kind, width_text, code, name = body[:4]
            if not width_text.isdigit() or int(width_text) < 1:
                raise VcdError(f"$var {name} の幅 {width_text} が正しくありません")
            bit_range = ""
            if len(body) == 5:
                # A range that spans the whole width, such as [7:0], belongs to the variable;
                # anything else (a single bit of a vector) stays part of the name.
                found = RANGE.fullmatch(body[4])
                if found and found[2] is not None and abs(int(found[1]) - int(found[2])) + 1 == int(width_text):
                    bit_range = body[4]
                else:
                    name += body[4]
            var = Var(code, kind, int(width_text), name, tuple(scope), bit_range)
            if code in by_code:
                if by_code[code].width != var.width:
                    raise VcdError(f"識別子 {code} が幅の違う変数に使われています")
            else:
                by_code[code] = var
            vcd.vars.append(var)
        else:
            raise VcdError(f"定義部に知らない語 {token} があります")
    else:
        raise VcdError("$enddefinitions がありません")
    if scope:
        raise VcdError("$scope が閉じていません")

    time = 0
    seen_time = False
    for code in by_code:
        vcd.times[code] = []
        vcd.values[code] = []

    def record(code: str, value: str) -> None:
        var = by_code.get(code)
        if var is None:
            raise VcdError(f"定義のない識別子 {code} に値があります")
        value = _extend(value, var.width)
        times = vcd.times[code]
        if times and times[-1] == time:
            vcd.values[code][-1] = value
        else:
            times.append(time)
            vcd.values[code].append(value)

    while i < n:
        token = tokens[i]
        i += 1
        if token in ("$dumpvars", "$dumpon", "$dumpoff", "$dumpall", "$end"):
            continue
        if token == "$comment":
            _, i = section(i)
            continue
        if token.startswith("#"):
            if not token[1:].isdigit():
                raise VcdError(f"時刻 {token} が正しくありません")
            new_time = int(token[1:])
            if seen_time and new_time < time:
                raise VcdError(f"時刻が戻っています（{time} の後に {new_time}）")
            time, seen_time = new_time, True
            continue
        head = token[0].lower()
        if head in "01xz":
            record(token[1:], head)
        elif head == "b":
            bits = token[1:].lower()
            if not BITS.fullmatch(bits) or i >= n:
                raise VcdError(f"ベクトルの値 {token} が正しくありません")
            record(tokens[i], bits)
            i += 1
        else:
            raise VcdError(f"値の変化 {token} を読めません（実数や文字列は扱いません）")
    vcd.end_time = time
    return vcd
