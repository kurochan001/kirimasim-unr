"""A conservative reading of the DUT's text: tokens, module items, statements and the uses of a name.

UNR does not elaborate SystemVerilog; the simulator and the checkers do. The
target tables' monitors are written into the top module, where names resolve
in the module's scope, and a toggle target holds only for a register of the
clock. These checks read the text to refuse what they cannot place: they may
refuse a design that is fine, never accept one they cannot read (review of
U4a). Comments and the contents of strings are blanked first, so positions
stay.

- ``Module`` finds ``module <top>`` and splits its body into items: the
  procedural blocks (``always``, ``always_ff``, ``always_comb``,
  ``always_latch``, ``initial``, ``final``) with their event control and their
  whole statement, the blocks of functions, tasks, generate regions and
  constructs, clocking, specify and the like, continuous assignments, and the
  other items up to their ``;`` (declarations, instances, assertions).
- ``Module.uses`` classifies each use of a name as a read or a possible
  write: in the condition of a control statement or an assertion, read; as an
  argument of a call or a port connection, a possible write; otherwise a
  write by the assignment that follows it in its statement, if one does.
  Doubt is a write.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

TOKEN = re.compile(
    r"\$?[A-Za-z_][A-Za-z0-9_$]*"
    r"|\d[\d_]*(?:\.\d+)?\s*'[sS]?[bBoOdDhH]\s*[0-9a-fA-F_xXzZ?]+|'[sS]?[bBoOdDhH]\s*[0-9a-fA-F_xXzZ?]+|'[01xXzZ]"
    r"|\d[\d_]*(?:\.\d+)?"
    r"|<<<=|>>>=|<<=|>>=|===|!==|==\?|!=\?|==|!=|<=|>=|&&|\|\||->>|->|<->|\+\+|--|[-+*/%&|^]=|::|##"
    r"|\S")
PROCEDURAL = ("always", "always_ff", "always_comb", "always_latch", "initial", "final")
BLOCKS = {"function": "endfunction", "task": "endtask", "generate": "endgenerate", "clocking": "endclocking",
          "specify": "endspecify", "covergroup": "endgroup", "property": "endproperty",
          "sequence": "endsequence", "config": "endconfig", "primitive": "endprimitive", "let": ";"}
NESTED = ("module", "macromodule", "program", "interface", "checker", "class", "package")
ASSIGNMENT = ("=", "<=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", "<<<=", ">>>=")
OPENERS = {"(": ")", "[": "]", "{": "}"}
# A use inside these parentheses is read: the condition of a statement, an event control, an assertion.
READ_CONTEXT = ("if", "case", "casez", "casex", "randcase", "while", "repeat", "wait", "iff", "foreach", "@",
                "property", "sequence", "assert", "assume", "cover", "restrict", "expect", "disable")
# System functions and tasks that do not write their arguments.
PURE = ("$past", "$rose", "$fell", "$stable", "$changed", "$sampled", "$countones", "$onehot", "$onehot0",
        "$isunknown", "$signed", "$unsigned", "$clog2", "$bits", "$size", "$high", "$low", "$left", "$right",
        "$display", "$displayb", "$displayh", "$displayo", "$write", "$strobe", "$monitor", "$info",
        "$warning", "$error", "$fatal", "$countbits", "$typename")
STATEMENT_KEYWORDS = ("if", "else", "case", "casez", "casex", "randcase", "unique", "unique0", "priority", "for",
                      "foreach", "while", "do", "repeat", "forever", "return", "break", "continue", "disable",
                      "wait", "wait_order", "assert", "assume", "cover", "restrict", "expect", "begin", "fork",
                      "end", "join", "join_any", "join_none", "force", "release", "assign", "deassign",
                      "void", "endcase", "randsequence")


def blank(text: str) -> str:
    """The text with comments and the contents of strings replaced by spaces (newlines kept)."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out[i:j] = " " * (j - i)
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out[i:j] = [c if c == "\n" else " " for c in text[i:j]]
            i = j
        elif text[i] == '"':
            j = i + 1
            while j < n and text[j] != '"' and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out[i + 1:min(j, n)] = [c if c == "\n" else " " for c in text[i + 1:min(j, n)]]
            i = j + 1
        else:
            i += 1
    return "".join(out)


def tokens(text: str) -> list[tuple[str, int]]:
    """The tokens of a text without comments, with their offsets."""
    return [(m.group(0), m.start()) for m in TOKEN.finditer(text)]


def offset(text: str, line: int, column: int) -> int:
    """The offset of a 1-based line and column (len(text) when out of range).

    Columns count UTF-8 bytes, as kirimasim writes them (its SIR_SPEC 1, issue
    #279) and slang gives them, so ``text`` must be the source as read:
    ``blank`` puts one space for each character of a comment.
    """
    lines = text.split("\n")
    if line < 1 or line > len(lines) or column < 1:
        return len(text)
    row = lines[line - 1].encode("utf-8")
    if column > len(row) + 1:
        return len(text)
    try:
        before = row[:column - 1].decode("utf-8")
    except UnicodeDecodeError:
        return len(text)  # Inside a character.
    return sum(len(x) + 1 for x in lines[:line - 1]) + len(before)


@dataclass
class Item:
    kind: str  # A procedural keyword, a block keyword, "generate", "assign" or "item".
    first: int  # Token indices: first and one past the last.
    last: int
    header: str = ""  # A procedural block's event control, as written (spaces squeezed).
    body: int = 0  # The token index of its statement.


class ReadError(Exception):
    pass


class Module:
    """The tokens of one module of the DUT and its items (raises ReadError when the text cannot be placed)."""

    def __init__(self, text: str, top: str) -> None:
        self.source = text
        self.top = top
        self.text = blank(text)
        self.tokens = tokens(self.text)
        words = [t for t, _ in self.tokens]
        start = next((i for i in range(len(words) - 1)
                      if words[i] in ("module", "macromodule") and words[i + 1] == top), None)
        if start is None:
            raise ReadError(f"module {top} が見つかりません")
        self.header = (start, self._to_semicolon(start))
        self.first = self.header[1]
        end = next((i for i in range(self.first, len(words)) if words[i] in ("endmodule",) + NESTED), None)
        if end is None or words[end] != "endmodule":
            raise ReadError(f"module {top} の中に入れ子の宣言（{words[end] if end else 'endmodule なし'}）があります")
        self.last = end
        self.groups = self._groups()
        self.items = self._items()

    def word(self, i: int) -> str:
        return self.tokens[i][0] if 0 <= i < len(self.tokens) else ""

    def at(self, position: int) -> int | None:
        """The index of the token starting at a text offset."""
        return next((i for i, (_, start) in enumerate(self.tokens) if start == position), None)

    def locate(self, line: int, column: int) -> int | None:
        """The index of the token at a 1-based line and byte column, as the coverage gives them."""
        return self.at(offset(self.source, line, column))

    def _path_head(self, i: int) -> str:
        """The first name of the hierarchical path that ends at ``i``: ``top`` for ``top.u[0].x``."""
        while self.word(i - 1) == ".":
            i -= 2
            while self.word(i) == "]":
                depth = 0
                while i >= 0:
                    depth += {"]": 1, "[": -1}.get(self.word(i), 0)
                    i -= 1
                    if depth == 0:
                        break
        return self.word(i)

    def absolute(self, i: int) -> bool:
        """Whether the name at ``i`` is reached by a path from the top module's name or ``$root``."""
        return self.word(i - 1) == "." and self._path_head(i) in (self.top, "$root")

    def outside_uses(self, name: str) -> list[int]:
        """Uses of ``name`` by such a path in the other modules of the text."""
        return [i for i in range(len(self.tokens))
                if not self.first <= i < self.last and self.word(i) == name and self.absolute(i)]

    def _groups(self) -> list[tuple[int, ...]]:
        """For each token, the indices of the open brackets around it (innermost last)."""
        stack: list[int] = []
        found = []
        for i, (word, _) in enumerate(self.tokens):
            if word in (")", "]", "}"):
                if not stack or OPENERS[self.tokens[stack[-1]][0]] != word:
                    raise ReadError(f"{self.where(i)} の括弧が対応していません")
                stack.pop()
            found.append(tuple(stack))
            if word in OPENERS:
                stack.append(i)
        return found

    def where(self, i: int) -> str:
        position = self.tokens[i][1] if i < len(self.tokens) else len(self.text)
        line = self.text.count("\n", 0, position) + 1
        return f"{line} 行"

    def _close(self, i: int) -> int:
        """The index after the bracket group opened at ``i``."""
        depth = 0
        for j in range(i, len(self.tokens)):
            word = self.word(j)
            if word in OPENERS:
                depth += 1
            elif word in (")", "]", "}"):
                depth -= 1
                if depth == 0:
                    return j + 1
        raise ReadError(f"{self.where(i)} の括弧が閉じていません")

    def _to_semicolon(self, i: int) -> int:
        """The index after the next ``;`` outside brackets."""
        j = i
        while j < len(self.tokens):
            word = self.word(j)
            if word in OPENERS:
                j = self._close(j)
                continue
            if word == ";":
                return j + 1
            j += 1
        raise ReadError(f"{self.where(i)} からの文が ; で終わりません")

    def _matching(self, i: int, opens: tuple[str, ...], closes: tuple[str, ...]) -> int:
        depth = 0
        for j in range(i, self.last):
            word = self.word(j)
            if word in opens:
                depth += 1
            elif word in closes:
                depth -= 1
                if depth == 0:
                    return j + 1
        raise ReadError(f"{self.where(i)} の {self.word(i)} が閉じていません")

    def _event(self, i: int) -> int:
        """The index after an event control or delay at ``i`` (``@(...)``, ``@*``, ``@x``, ``#n``, ``#(...)``)."""
        j = i + 1
        if self.word(j) == "(":
            return self._close(j)
        return j + 1

    def _to(self, i: int, word: str) -> int:
        for j in range(i, self.last):
            if self.word(j) == word:
                return j
        raise ReadError(f"{self.where(i)} から {word} が見つかりません")

    def statement(self, i: int) -> int:
        """The index after the procedural statement starting at ``i``."""
        word = self.word(i)
        if word in ("@", "#"):
            return self.statement(self._event(i))
        if word in ("begin", "fork"):
            return self._matching(i, ("begin", "fork"), ("end", "join", "join_any", "join_none"))
        if word in ("unique", "unique0", "priority"):
            return self.statement(i + 1)
        if word == "if":
            j = self.statement(self._close(i + 1))
            return self.statement(j + 1) if self.word(j) == "else" else j
        if word in ("case", "casez", "casex", "randcase"):
            return self._matching(i, ("case", "casez", "casex", "randcase"), ("endcase",))
        if word in ("for", "while", "repeat", "foreach"):
            return self.statement(self._close(i + 1))
        if word == "forever":
            return self.statement(i + 1)
        if word == "do":
            j = self.statement(i + 1)
            if self.word(j) != "while":
                raise ReadError(f"{self.where(i)} の do に while がありません")
            return self._to_semicolon(j)
        if word == "wait" and self.word(i + 1) == "(":
            j = self._close(i + 1)
            return j + 1 if self.word(j) == ";" else self.statement(j)
        if word in ("assert", "assume", "cover") and self.word(i + 1) != "property":
            j = i + 1
            while self.word(j) in ("final", "#") or (self.word(j - 1) == "#" and self.word(j) == "0"):
                j += 1
            j = self._close(j)
            if self.word(j) == ";":
                return j + 1
            if self.word(j) != "else":
                j = self.statement(j)
            return self.statement(j + 1) if self.word(j) == "else" else j
        if re.fullmatch(r"[A-Za-z_]\w*", word) and self.word(i + 1) == ":" and word not in STATEMENT_KEYWORDS:
            return self.statement(i + 2)  # A label.
        if word == ";":
            return i + 1
        return self._to_semicolon(i)

    def _items(self) -> list[Item]:
        items = []
        i = self.first
        while i < self.last:
            word = self.word(i)
            if word == "(" and self.word(i + 1) == "*" and self.word(i + 2) != ")":
                i = self._close(i)  # An attribute, (* ... *).
                continue
            if word in PROCEDURAL:
                j = i + 1
                header = ""
                if self.word(j) == "@":
                    k = self._event(j)
                    header = " ".join(self.word(x) for x in range(j, k))
                    j = k
                end = self.statement(j)
                items.append(Item(word, i, end, header, j))
            elif word in BLOCKS:
                end = self._to(i + 1, BLOCKS[word]) + 1
                items.append(Item(word, i, end))
            elif word in ("if", "for", "case", "casez", "casex", "begin"):
                # A generate construct: its items live in generate blocks, under other names.
                end = self._generate(i)
                items.append(Item("generate", i, end))
            elif word in ("assign",):
                end = self._to_semicolon(i)
                items.append(Item("assign", i, end))
            else:
                end = self._to_semicolon(i)
                items.append(Item("item", i, end))
            i = end
        return items

    def _generate(self, i: int) -> int:
        word = self.word(i)
        if word == "begin":
            return self._matching(i, ("begin",), ("end",))
        if word in ("case", "casez", "casex"):
            return self._matching(i, ("case", "casez", "casex"), ("endcase",))
        j = self._generate_item(self._close(i + 1))
        while word == "if" and self.word(j) == "else":
            j = self._generate_item(j + 1)
        return j

    def _generate_item(self, i: int) -> int:
        word = self.word(i)
        if word in ("if", "for", "case", "casez", "casex", "begin"):
            return self._generate(i)
        if word in PROCEDURAL:
            j = i + 1
            if self.word(j) == "@":
                j = self._event(j)
            return self.statement(j)
        if word in BLOCKS:
            return self._to(i + 1, BLOCKS[word]) + 1
        return self._to_semicolon(i)

    def item(self, token: int) -> Item | None:
        return next((x for x in self.items if x.first <= token < x.last), None)

    def declares(self, item: Item) -> bool:
        """Whether a procedural block declares names of its own (in any begin or fork block of it)."""
        for i in range(item.first, item.last):
            if self.word(i) not in ("begin", "fork"):
                continue
            j = i + 1
            if self.word(j) == ":":
                j += 2
            if not self._statement_start(j):
                return True
        return False

    def _statement_start(self, i: int) -> bool:
        """Whether the item at ``i`` of a block is a statement (a declaration otherwise; doubt is a declaration)."""
        word = self.word(i)
        if word in STATEMENT_KEYWORDS or word in ("@", "#", "{", ";", "->", "->>") or word.startswith("$"):
            return True
        if not re.fullmatch(r"[A-Za-z_]\w*", word):
            return False
        if self.word(i + 1) == ":" and self.word(i + 2) != ":":
            return True  # A label.
        j = i + 1
        while True:
            if self.word(j) == "." and re.fullmatch(r"[A-Za-z_]\w*", self.word(j + 1)):
                j += 2
            elif self.word(j) == "[":
                j = self._close(j)
            else:
                break
        return self.word(j) in ASSIGNMENT + ("++", "--", "(", ";")

    def uses(self, name: str, skip: int | None = None) -> list[tuple[int, str]]:
        """Every use of ``name`` in the body as (token index, how), ``skip`` being its declaration.

        How: "" for a read; the assignment operator (``<=``, ``=``, ``+=``, ...)
        when the use is in an assignment's target; "step" for ``++`` and
        ``--``; "call" for an argument of a call or a port connection, or a
        ``for`` header. Doubt is a write.
        """
        found = []
        for i in range(self.first, self.last):
            if self.word(i) != name or i == skip:
                continue
            before = self.word(i - 1)
            if before == "::":
                continue  # A package's item.
            if before == "." and self.word(i - 2) not in ("(", ",") and not self.absolute(i):
                continue  # A member, or a name in another instance.
            if before == "." and self.word(i + 1) == "(":
                continue  # A named port connection: the port of the instance.
            found.append((i, self._how(i)))
        return found

    def _how(self, i: int) -> str:
        if self.word(i - 1) == "." and self.word(i - 2) in ("(", ","):
            return "call"  # An implicit port connection (.name).
        if self.word(i - 1) in ("++", "--") or self.word(i + 1) in ("++", "--"):
            return "step"
        groups = self.groups[i]
        for opener in reversed(groups):
            if self.word(opener) != "(":
                continue
            before = self.word(opener - 1)
            if before in READ_CONTEXT:
                return ""
            if before in PURE or before == "#":
                continue
            if before == "for" or (re.fullmatch(r"\$?[A-Za-z_][A-Za-z0-9_$]*", before)
                                   and before not in STATEMENT_KEYWORDS):
                return "call"  # An argument of a call, a port connection, or a for header.
        # At the statement's level (outside every bracket): an assignment after the use, before the
        # statement ends, writes it ({q, r} = ..., q[i] <= ..., s.a = ...; a case label too).
        depth = len(groups)
        for j in range(i + 1, self.last):
            word = self.word(j)
            if word in OPENERS:
                depth += 1
            elif word in (")", "]", "}"):
                depth -= 1
            elif depth == 0 and word in (";", "begin", "end", "else", "endcase"):
                return ""
            elif depth == 0 and word in ASSIGNMENT:
                return word
        return ""
