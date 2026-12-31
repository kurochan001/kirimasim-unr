"""P12 M5 events for a known, initialized register with constant assignments."""

from dataclasses import dataclass
import re

from .errors import InputError
from .plan import fsm_arm


@dataclass(frozen=True)
class Event:
    width: int
    initial: int
    source: int | None = None
    destination: int | None = None

    @property
    def starts_here(self) -> bool:
        # The time-zero observation belongs to a state, never to an arc.
        return self.source is None and self.destination == self.initial

    def observation(self, signal: str) -> tuple[str, str]:
        """Predicates on adjacent register samples, independent of the next-value expression."""
        assert self.destination is not None
        at = f"{signal} == {self.width}'d{self.destination}"
        before = f"!({at})" if self.source is None else f"{signal} == {self.width}'d{self.source}"
        return before, at


def event(initial: str, arm: str, src: str, where: str) -> Event:
    match = re.fullmatch(r"([1-9][0-9]?)'d(0|[1-9][0-9]{0,19})", initial)
    if not match or int(match[1]) > 64 or int(match[2]) >= 1 << int(match[1]):
        raise InputError(src, where + ".initial", "幅1〜64の符号なし10進定数が必要です")
    width, start = int(match[1]), int(match[2])
    if not fsm_arm(arm):
        raise InputError(src, where + ".arm", "状態か異なる2状態間の遷移が必要です")
    if arm in ("state@unknown", "state@other", "arc@other"):
        return Event(width, start)
    numbers = arm.split("@")[1].split("-")
    if any(len(n) > 20 or int(n) >= 1 << width for n in numbers):
        raise InputError(src, where + ".arm", "状態の値がレジスタの幅を超えています")
    return Event(width, start, int(numbers[0]) if len(numbers) == 2 else None, int(numbers[-1]))


def complete(events: list[tuple[int, str, Event]]) -> bool:
    """The complete numeric order of values and arcs, including catch-alls (M5)."""
    first = events[0][2]
    if any((e.width, e.initial) != (first.width, first.initial) for _, _, e in events):
        return False
    values = {e.destination for _, _, e in events if e.source is None and e.destination is not None}
    arcs = {(e.source, e.destination) for _, _, e in events if e.source is not None}
    if len(values) < 2 or first.initial not in values or any(a not in values or b not in values for a, b in arcs):
        return False
    arms = [f"state@{v}" for v in sorted(values)]
    if len(values) < 1 << first.width:
        arms.append("state@other")
    arms.append("state@unknown")
    arms.extend(f"arc@{a}-{b}" for a, b in sorted(arcs))
    arms.append("arc@other")
    return sorted((i, arm) for i, arm, _ in events) == list(enumerate(arms))
