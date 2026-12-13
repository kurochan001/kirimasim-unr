"""Conservative text checks on the DUT source.

UNR does not evaluate SystemVerilog (spec BMC-02). These checks only read
the text to refuse what U1 cannot confirm: a cover whose condition may span
several samples, and an assertion failure in the replay that cannot be tied
to a labelled assert. When in doubt they refuse; they never accept a point.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Operators, system functions and keywords that make a property depend on
# more than one sample, or that U1 does not model. Matching any of them
# makes the cover UNSUPPORTED.
TEMPORAL = re.compile(
    r"##|\[\*|\[=|\[->|\|->|\|=>|"
    r"\$(?:past|rose|fell|stable|changed|future_gclk|past_gclk|rising_gclk|falling_gclk|"
    r"steady_gclk|changing_gclk|sampled)\b|"
    r"\b(?:intersect|throughout|within|first_match|until|s_until|until_with|s_until_with|"
    r"nexttime|s_nexttime|eventually|s_eventually|always|s_always|and|or|not|implies|iff|"
    r"if|else|case|disable|strong|weak|accept_on|reject_on|sync_accept_on|sync_reject_on|"
    r"sequence|property|matched|triggered)\b"
)
COVER = re.compile(
    r"(?P<label>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*cover\s+property\s*\(\s*@\s*\(\s*posedge\s+"
    r"(?P<clock>[A-Za-z_][A-Za-z0-9_]*)\s*\)(?P<expr>.*)\)\s*;\Z",
    re.S,
)
DECLARED = re.compile(r"\b(?:sequence|property)\s+([A-Za-z_][A-Za-z0-9_]*)\s*[;(]")
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
ASSERTION = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(assert|assume)\b")
EVENT = re.compile(r"\b(posedge|negedge|edge)\s+([A-Za-z_][A-Za-z0-9_$.]*)")


def strip_comments(text: str) -> str:
    """Replace comments with spaces, keeping every line and column in place."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] not in '"\n':
                i += 2 if text[i] == "\\" else 1
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                out[i] = " "
                i += 1
        elif text.startswith("/*", i):
            while i < n and not text.startswith("*/", i):
                if text[i] != "\n":
                    out[i] = " "
                i += 1
            for j in range(i, min(i + 2, n)):
                out[j] = " "
            i += 2
        else:
            i += 1
    return "".join(out)


@dataclass(frozen=True)
class CoverCheck:
    single_sample: bool
    message: str
    reason: str = "COVER_NOT_SINGLE_SAMPLE"


def check_clocks(text: str, clock: str) -> str | None:
    """Why the DUT is outside U1's single ``posedge clock`` scope, or None.

    Every edge event in the source must be ``posedge`` of the planned clock.
    An asynchronous reset or a second clock is refused (spec BMC-01).
    """
    events = sorted({f"{edge} {name}" for edge, name in EVENT.findall(strip_comments(text))})
    others = [event for event in events if event != f"posedge {clock}"]
    if others:
        return (f"DUT に posedge {clock} 以外のイベント（{', '.join(others)}）があります。"
                f"U1 は単一の posedge {clock} で同期更新する設計だけを扱います")
    return None


def check_cover(text: str, line: int, column: int, label: str, clock: str) -> CoverCheck:
    """Whether the cover at ``line``:``column`` is ``label: cover property (@(posedge clock) e);``
    with a condition that needs only the current sample."""
    clean = strip_comments(text)
    lines = clean.split("\n")
    if not 1 <= line <= len(lines) or not 1 <= column <= len(lines[line - 1]) + 1:
        return CoverCheck(False, f"DUT ソースに {line} 行 {column} 列がありません")
    offset = sum(len(row) + 1 for row in lines[: line - 1]) + column - 1
    end = clean.find(";", offset)
    if end < 0:
        return CoverCheck(False, f"{line} 行の cover の終わり（;）が見つかりません")
    statement = clean[offset : end + 1]
    match = COVER.match(statement)
    if not match or match["label"] != label:
        return CoverCheck(False, f"{line} 行は `{label}: cover property (@(posedge {clock}) 条件);` "
                                 "の形ではありません。U1 はこの形の cover だけを扱います")
    if match["clock"] != clock:
        return CoverCheck(False, f"cover のクロックが {match['clock']} で、計画の {clock} と違います",
                          "CLOCK_NOT_SUPPORTED")
    expr = match["expr"]
    temporal = TEMPORAL.search(expr)
    if temporal:
        return CoverCheck(False, f"条件に {temporal.group(0)} があり、1サンプルで決まる条件と確かめられません")
    declared = set(DECLARED.findall(clean))
    used = declared & set(WORD.findall(expr))
    if used:
        return CoverCheck(False, f"条件が名前付きの sequence か property（{', '.join(sorted(used))}）を使っています")
    return CoverCheck(True, "")


def assertion_label(text: str, line: int) -> tuple[str, str] | None:
    """The (label, assert|assume) of the single labelled assertion on ``line``."""
    lines = strip_comments(text).split("\n")
    if not 1 <= line <= len(lines):
        return None
    found = ASSERTION.findall(lines[line - 1])
    return found[0] if len(found) == 1 else None
