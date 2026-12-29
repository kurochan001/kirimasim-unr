"""Conservative text checks on the DUT source.

UNR does not evaluate SystemVerilog (spec BMC-02). These checks only read
the text to refuse what U1 cannot confirm: a cover whose condition may span
several samples, and an assertion failure in the replay that cannot be tied
to a labelled assert. When in doubt they refuse; they never accept a point.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator

from . import rtl

# Operators, system functions and keywords that make a property depend on
# more than one sample, or that U1 does not model. Matching any of them
# makes the cover UNSUPPORTED. ([+] is [*1:$]; #-# and #=# are followed-by.)
TEMPORAL = re.compile(
    r"##|#-#|#=#|\[\s*(?:\*|=|->|\+\s*\])|\|->|\|=>|"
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
EDGE = re.compile(r"\b(posedge|negedge|edge)\b")
EVENT_CONTROL = re.compile(r"@\s*(\(|[A-Za-z_][A-Za-z0-9_$.]*)")
MACRO = re.compile(r"`([A-Za-z_][A-Za-z0-9_$]*)")
DEFINE = re.compile(r"`define\s+([A-Za-z_][A-Za-z0-9_$]*)((?:[^\n]*\\\r?\n)*[^\n]*)")
CONDITIONAL = re.compile(r"`(?:(?:ifdef|ifndef|elsif)\s+[A-Za-z_][A-Za-z0-9_$]*|(?:else|endif)\b)")
LET = re.compile(r"\blet\s+([A-Za-z_][A-Za-z0-9_]*)([^;]*);")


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


def _event_terms(text: str, start: int) -> Iterator[str]:
    """The terms of the event expression at ``start``, up to the bracket that closes it or a ``;``.

    Terms are separated by ``,`` or ``or``; an ``iff`` condition is left out, and so are parentheses
    around a whole term.
    """
    depth, first, i = 0, start, start
    while i <= len(text):
        char = text[i] if i < len(text) else ";"
        word = WORD.match(text, i)
        if depth == 0 and (char in ",;)]}" or (word and word[0] in ("or", "iff"))):
            term = " ".join(text[first:i].split())
            while term.startswith("(") and term.endswith(")"):
                term = term[1:-1].strip()
            yield term
            if word and word[0] == "iff":
                # Skip the condition: it ends at the next separator of this level.
                i = word.end()
                while i < len(text) and not (depth == 0 and (
                        text[i] in ",;)]}" or ((found := WORD.match(text, i)) and found[0] == "or"))):
                    depth += (text[i] in "([{") - (text[i] in ")]}")
                    found = WORD.match(text, i)
                    i = found.end() if found else i + 1
                char, word = (text[i] if i < len(text) else ";"), WORD.match(text, i)
            if char in ";)]}":
                return
            i = first = word.end() if word else i + 1
            continue
        depth += (char in "([{") - (char in ")]}")
        i = word.end() if word else i + 1


def check_self_contained(text: str) -> str | None:
    """Why ``formal.source`` is not the whole DUT, or None (spec BMC-01: one self-contained file).

    UNR reads and hashes this file alone. Text that the checkers and the
    simulator would add from another file escapes the checks of this module
    and the record of the inputs, even where an absolute path makes it work.
    """
    if re.search(r"`include\b", rtl.blank(text)):
        return ("DUT が `include で別のファイルを読みます。UNR は formal.source だけを読んで検査と記録をするので、"
                "自己完結した1ファイルの DUT だけを扱います")
    return None


def check_clocks(text: str, clock: str) -> str | None:
    """Why the DUT is outside U1's single ``posedge clock`` scope, or None.

    Every edge event in the source must be ``posedge`` of the planned clock,
    written as its plain name (parentheses aside), and no event control may
    wait for the clock without an edge. An asynchronous reset, a second clock
    or an expression this cannot read is refused (spec BMC-01).
    """
    clean = rtl.blank(text)
    events = {f"{m[1]} {next(_event_terms(clean, m.end()))}" for m in EDGE.finditer(clean)}
    for control in EVENT_CONTROL.finditer(clean):
        terms = _event_terms(clean, control.end()) if control[1] == "(" else [control[1]]
        events |= {f"@({clock})（エッジの指定なし）" for term in terms if term == clock}
    others = sorted(events - {f"posedge {clock}"})
    if others:
        return (f"DUT に posedge {clock} 以外のイベント（{', '.join(others)}）があります。"
                f"U1 は単一の posedge {clock} で同期更新する設計だけを扱います")
    return None


def check_cover(text: str, line: int, column: int, label: str, clock: str, top: str) -> CoverCheck:
    """Whether the cover at ``line``:``column`` (in bytes, as the coverage gives it) is
    ``label: cover property (@(posedge clock) e);`` with a condition that needs only the current sample.

    The macros and ``let`` declarations that the condition uses are read too.
    A ``label`` with a path (``counts[2].cp``) must be in a generate block of
    ``top`` (``check_block``)."""
    path, _, label = label.rpartition(".")
    clean = strip_comments(text)
    offset = rtl.offset(text, line, column)
    if offset == len(text):
        return CoverCheck(False, f"DUT ソースに {line} 行 {column} 列がありません")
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
    declared = set(DECLARED.findall(clean))
    for name, part in _condition_parts(clean, match["expr"]):
        where = f"条件が使う {name} の定義" if name else "条件"
        if part is None:
            return CoverCheck(False, f"条件が使う {name} の定義が DUT のファイルになく、1サンプルで決まる条件と"
                                     "確かめられません")
        temporal = TEMPORAL.search(part)
        if temporal:
            return CoverCheck(False, f"{where}に {temporal.group(0)} があり、1サンプルで決まる条件と確かめられません")
        used = declared & set(WORD.findall(part))
        if used:
            return CoverCheck(False, f"{where}が名前付きの sequence か property（{', '.join(sorted(used))}）を使っています")
    return check_block(text, line, column, clock, top) if path else CoverCheck(True, "")


def check_block(text: str, line: int, column: int, clock: str, top: str) -> CoverCheck:
    """Whether the cover at ``line``:``column`` is in a generate block of ``top``, where ``clock`` is the port of ``top``.

    Its path in the coverage does not tell a generate block from a lower
    instance, whose clock can be another signal, and a generate block can
    declare a name of its own for the clock. All generate constructs around the
    cover are read, with both sides of every `` `ifdef ``.
    """
    # Without the directive lines, a construct starts where its keyword is. Every position stays.
    clean = CONDITIONAL.sub(lambda m: " " * len(m[0]), strip_comments(text))
    try:
        module = rtl.Module(clean, top)
    except rtl.ReadError as error:
        return CoverCheck(False, f"generate ブロックを読めません（{error}）", "SCOPE_NOT_SUPPORTED")
    words = [word for word, _ in module.tokens]
    if any(word == top and words[i - 1] not in ("module", "macromodule", ":", "bind") and words[i + 1] != "."
           for i, word in enumerate(words[:-1])):
        return CoverCheck(False, f"DUT のファイルの中に {top} のインスタンスがあり、cover の階層を特定できません",
                          "SCOPE_NOT_SUPPORTED")
    token = module.at(rtl.offset(text, line, column))
    item = module.item(token) if token is not None else None
    if item is None or item.kind != "generate":
        return CoverCheck(False, f"{line} 行の cover は {top} の generate ブロックの中にありません。"
                                 "下の階層のインスタンスの cover は対象外です", "SCOPE_NOT_SUPPORTED")
    first, last = module.tokens[item.first][1], module.tokens[item.last - 1][1]
    for name, part in _condition_parts(module.text, module.text[first:last]):
        where = f"generate ブロックが使う {name} の定義" if name else "generate ブロックの中"
        if part is None:
            return CoverCheck(False, f"{where}が DUT のファイルになく、クロックを確かめられません", "CLOCK_NOT_SUPPORTED")
        used = [word for word, _ in rtl.tokens(part)]
        if "``" in part or "import" in used or any(
                word == clock and (used[i - 1] if i else "") not in ("posedge", ".", "(") for i, word in enumerate(used)):
            return CoverCheck(False, f"{where}に {clock} の宣言か、確かめられない使い方があります。"
                                     f"cover のクロックが {top} の入力ポートだと言えません", "CLOCK_NOT_SUPPORTED")
    return CoverCheck(True, "")


def _condition_parts(clean: str, expr: str) -> Iterator[tuple[str, str | None]]:
    """The condition, then the definition of every macro and ``let`` it uses, directly or not.

    Gives (name, text): an empty name for the condition itself, and None for
    the text of a macro that the file does not define. A name defined more
    than once gives every definition.
    """
    definitions: dict[str, list[str]] = {}
    for name, body in DEFINE.findall(clean):
        definitions.setdefault("`" + name, []).append(body)
    for name, body in LET.findall(clean):
        definitions.setdefault(name, []).append(body)
    yield "", expr
    seen: set[str] = set()
    pending = [expr]
    while pending:
        part = pending.pop()
        macros = {"`" + name for name in MACRO.findall(part)}
        lets = {name for name in WORD.findall(part) if name in definitions}
        for name in sorted((macros | lets) - seen):
            seen.add(name)
            for body in definitions.get(name, [None]):
                yield name, body
                if body is not None:
                    pending.append(body)


def assertion_label(text: str, line: int) -> tuple[str, str] | None:
    """The (label, assert|assume) of the single labelled assertion on ``line``."""
    lines = rtl.blank(text).split("\n")
    if not 1 <= line <= len(lines):
        return None
    if len(re.findall(r"\b(?:assert|assume)\b", lines[line - 1])) != 1:
        return None
    found = ASSERTION.findall(lines[line - 1])
    return found[0] if len(found) == 1 else None


# The fork's VCD has no "state" field. In particular, a name such as
# q[0] can also come from a partial assignment to a packed register.
_ARRAY = re.compile(
    r"(?:logic|reg)\s*(?:signed\s+|unsigned\s+)?"
    r"(?:\[\s*(-?[0-9]{1,9})\s*:\s*(-?[0-9]{1,9})\s*\])?\s*"
    r"([a-zA-Z_][a-zA-Z_0-9]*)\s*\[\s*(-?[0-9]{1,9})(?:\s*:\s*(-?[0-9]{1,9}))?\s*\]\s*;"
)


def memory_words(text: str, top: str, words: dict[str, int]) -> dict[str, bool]:
    """Confirmed top-level words and whether the array is only ever written.

    This is a sufficient condition, not a cone-of-influence approximation.
    Require a literal declaration and account for every occurrence of its
    name, including references in other modules, assertions and indices.
    """
    if not words:
        return {}
    try:
        module = rtl.Module(text, top)
    except rtl.ReadError:
        return {}
    if re.search(r"`(?!timescale\b)|\\|\.\s*\*", module.text):
        return {}
    confirmed = {}
    for item in module.items:
        if item.kind != "item" or module.word(item.first) not in ("logic", "reg"):
            continue
        start = module.tokens[item.first][1]
        m = _ARRAY.fullmatch(module.text[start:module.tokens[item.last - 1][1] + 1])
        if not m:
            continue
        left, right, name, first, last = m.groups()
        width = abs(int(left) - int(right)) + 1 if left and right else 1
        if last is None and int(first) <= 0:
            continue
        low, high = sorted((int(first), int(last))) if last else (0, int(first) - 1)
        declaration = module.at(start + m.start(3))
        if declaration is None:
            continue
        uses = [i for i, (token, _) in enumerate(module.tokens) if token == name and i != declaration]
        write_only = bool(uses) and all(_word_write(module, i) for i in uses)
        for word, size in words.items():
            base, _, index = word.rpartition("[")
            if base == name and size == width and low <= int(index[:-1]) <= high:
                confirmed[word] = write_only
    return confirmed


def _word_write(module: rtl.Module, i: int) -> bool:
    """A whole word at the start of a nonblocking assignment, never a comparison."""
    item = module.item(i)
    return bool(item and item.kind == "always_ff" and not module.groups[i]
                and module.word(i - 1) in ("begin", ";", "end", "else", ")")
                and module.word(i + 1) == "[" and module.word(i + 3) == "]"
                and module.word(i + 4) == "<=")
