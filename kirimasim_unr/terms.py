"""Independent reference for P12 M4 two-term && / || in clocked statements.

The producer supplies the operands from slang and a two-valued goal per
searchable arm. Check that goal against the truth table, and compare all
eleven arms (including X and short circuit) with the simulator. Never put
a case comparison or an X-only target into the formal model.
"""

from dataclasses import dataclass
from itertools import product

ARMS = ("true@0", "false@0", "true-masked@0", "false-masked@0", "unknown@0",
        "true@1", "false@1", "true-masked@1", "false-masked@1", "unknown@1", "skipped@1")

# Row = left truth, column = right truth, in the order false, true, unknown.
# The right truth is immaterial if the language skips it. When the result
# is unknown, a known operand never decides it (VALUE_SEMANTICS, P12 M4).
AND = (((1, 10), (1, 10), (1, 10)),
       ((2, 6), (0, 5), (2, 9)),
       ((4, 6), (4, 7), (4, 9)))
OR = (((1, 6), (3, 5), (3, 9)),
      ((0, 10), (0, 10), (0, 10)),
      ((4, 8), (4, 5), (4, 9)))


@dataclass(frozen=True)
class Terms:
    operator: str
    left: str
    right: str

    def four_state_only(self, ordinal: int) -> bool:
        return ordinal in (4, 9, 7 if self.operator == "&&" else 8)

    def needs_four_state_proof(self, ordinal: int) -> bool:
        # An X on a skipped right operand has no effect. An evaluated X
        # can mask a known left operand, or let the right operand decide.
        return ordinal in ((2, 6) if self.operator == "&&" else (3, 5))

    def _predicate(self, ordinal: int, simulation: bool) -> str:
        """A disjunction of pairs, independent of the producer's simplified formula."""
        def states(operand: str) -> tuple[str, ...]:
            if simulation:
                # Logical coercion is important for a multi-bit term such as 2'b1x.
                truth = f"(!(!({operand})))"
                return (f"({truth} === 1'b0)", f"({truth} === 1'b1)",
                        f"(({truth} !== 1'b0) && ({truth} !== 1'b1))")
            return (f"!({operand})", f"({operand})")

        table = AND if self.operator == "&&" else OR
        left, right = states(self.left), states(self.right)
        return " || ".join(f"({left[a]} && {right[b]})"
                           for a, b in product(range(len(left)), range(len(right)))
                           if ordinal in table[a][b]) or "1'b0"

    def _known(self) -> str:
        return " && ".join(f"((!({v}) === 1'b0) || (!({v}) === 1'b1))" for v in (self.left, self.right))

    def count(self, ordinal: int, condition: str) -> str:
        reference = self._predicate(ordinal, True)
        if not condition:
            return reference
        # Count the actual search condition wherever it claims to apply.
        return f"({self._known()}) ? (!(!({condition}))) : ({reference})"

    def violation(self, ordinal: int, condition: str, simulation: bool) -> str:
        reference = self._predicate(ordinal, False)
        differs = f"((!(!({condition}))) != ({reference}))"
        if not simulation:
            return differs
        # The binary goal makes no claim about a sample with an X/Z term.
        return f"{self._known()} && {differs}"
