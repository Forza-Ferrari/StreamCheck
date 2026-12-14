"""Immutable abstract states. Each reachable state preserves alias correlations."""

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Handle:
    site: int                    # byte offset of the opening call
    slot: int = 0                # distinguish simultaneously live loop iterations


# The probe represents one borrowed argument during must-close inference.
PROBE = Handle(-1)


class Sign(Enum):
    NONZERO = "nonzero"


Value = Handle | int | Sign | None     # None denotes an unknown value


def truth(value: Value) -> bool | None:
    return None if value is None else value != 0


@dataclass(frozen=True)
class State:
    bindings: frozenset[tuple[str, Value]] = frozenset()
    live: frozenset[Handle] = frozenset()

    def lookup(self, key: str) -> Value:
        return dict(self.bindings).get(key)

    def bind(self, key: str, value: Value) -> "State":
        bindings = dict(self.bindings)
        if value is None:
            bindings.pop(key, None)
        else:
            bindings[key] = value
        return State(frozenset(bindings.items()), self.live)

    def forget(self, keys: set[str]) -> "State":
        return State(frozenset((k, v) for k, v in self.bindings if k not in keys), self.live)

    def acquire(self, site: int) -> tuple["State", Handle]:
        slot = 0
        while Handle(site, slot) in self.live:
            slot += 1
        handle = Handle(site, slot)
        return State(self.bindings, self.live | {handle}), handle

    def release(self, handle: Handle) -> "State":
        remaining = frozenset((k, v) for k, v in self.bindings if v != handle)
        return State(remaining, self.live - {handle})

    def escape(self, handle: Handle) -> "State":
        # Escaping a borrowed argument is not evidence of closing it.
        return self if handle == PROBE else self.release(handle)

    def orphans(self) -> set[Handle]:
        named = {v for _, v in self.bindings}
        return set(self.live) - named - {PROBE}


@dataclass(frozen=True)
class Event:
    pos: int
    message: str


@dataclass(frozen=True)
class Step:
    """One outcome of the current statement, including its temporary result."""

    state: State
    value: Value = None
    events: tuple[Event, ...] = ()

    def result(self, value: Value) -> "Step":
        return Step(self.state, value, self.events)

    def note(self, pos: int, message: str) -> "Step":
        return Step(self.state, self.value, self.events + (Event(pos, message),))
