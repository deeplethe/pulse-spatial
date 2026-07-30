"""Members whose value is computed from other members of the same subject.

`flow_out > flow_in` and a window bounded by two varying signals both look like
they need a zone that moves. They do not. A derived difference against a
constant zone expresses the first, and two margins express the second, because
`a <= x <= b` iff `x - a >= 0` and `b - x >= 0`. Zones therefore stay constant,
`membership` keeps its signature, and the mechanized frame property keeps its
shape. See `docs/derived-signals-design.md`.

Everything here is **instantaneous**: a derived value changes only when one of
its inputs is sampled, never on its own as time passes. That is what keeps the
joint clock intact. The rate of change between consecutive samples qualifies,
which is the point -- a drop in rate of penetration or a spike in standpipe
pressure needs no new temporal semantics.

Windowed aggregates, which do change as values age out, are deliberately absent
and are the next step rather than part of this one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterable


class DerivationError(ValueError):
    """Raised for a malformed or circular derivation."""


@dataclass(frozen=True, slots=True)
class Derivation:
    """One computed member of one entity.

    ``inputs`` are member names of the same subject. ``compute`` receives their
    current values positionally and returns the derived value, or ``None`` when
    the value is not yet defined -- for a rate before a second sample exists,
    for instance. A ``None`` result removes the member rather than storing a
    placeholder, so a condition over it reads as false through the existing
    "atom with no value is false" rule instead of through a special case.
    """

    name: str
    inputs: tuple[str, ...]
    compute: Callable[..., Any]
    #: When set, ``compute`` receives the input's previous *sampled* value and
    #: the seconds since that sample, after the current value.  The previous
    #: input is what a rate needs; the previous derived value would be the
    #: previous rate, which is a different quantity.
    temporal: bool = False

    def __post_init__(self) -> None:
        if not self.name:
            raise DerivationError("A derivation requires a name")
        if not self.inputs:
            raise DerivationError(f"derivation {self.name!r} reads no member")
        if self.name in self.inputs:
            raise DerivationError(f"derivation {self.name!r} reads itself")
        if self.temporal and len(self.inputs) != 1:
            # With several inputs each has its own last-sample instant, so
            # "the elapsed time" would be ambiguous.  Refused rather than
            # resolved by picking one.
            raise DerivationError(
                f"temporal derivation {self.name!r} must read exactly one member"
            )


def _ordered(derivations: Iterable[Derivation]) -> tuple[Derivation, ...]:
    """Return an evaluation order in which inputs precede their readers.

    Rejects cycles, which would otherwise make the value depend on evaluation
    order rather than on the samples.
    """

    remaining = list(derivations)
    names = {item.name for item in remaining}
    if len(names) != len(remaining):
        raise DerivationError("derivation names must be unique")
    ordered: list[Derivation] = []
    resolved: set[str] = set()
    while remaining:
        ready = [
            item
            for item in remaining
            if all(source not in names or source in resolved for source in item.inputs)
        ]
        if not ready:
            stuck = ", ".join(sorted(item.name for item in remaining))
            raise DerivationError(f"derivations form a cycle: {stuck}")
        for item in ready:
            ordered.append(item)
            resolved.add(item.name)
        remaining = [item for item in remaining if item not in ready]
    return tuple(ordered)


class DerivationSet:
    """The derivations of one model, in dependency order."""

    __slots__ = ("_ordered", "_affects")

    def __init__(self, derivations: Iterable[Derivation] = ()) -> None:
        self._ordered = _ordered(derivations)
        self._affects = self._closure()

    def __iter__(self):
        return iter(self._ordered)

    def __len__(self) -> int:
        return len(self._ordered)

    @property
    def names(self) -> frozenset[str]:
        return frozenset(item.name for item in self._ordered)

    def _closure(self) -> dict[str, frozenset[str]]:
        """Map each member to itself plus everything derived from it.

        This is the set the frame property quantifies over: sampling a member
        can only change the bits of members in its closure, so a condition
        mentioning none of them cannot flip.
        """

        direct: dict[str, set[str]] = {}
        for item in self._ordered:
            for source in item.inputs:
                direct.setdefault(source, set()).add(item.name)
        closure: dict[str, set[str]] = {}
        # Reverse dependency order means every reader's own closure is already
        # known by the time we reach the member it reads.
        for item in reversed(self._ordered):
            reached = {item.name}
            for follower in direct.get(item.name, ()):  # pragma: no branch
                reached |= closure.get(follower, {follower})
            closure[item.name] = reached
        for source in direct:
            if source in closure:
                continue
            reached = {source}
            for follower in direct[source]:
                reached |= closure.get(follower, {follower})
            closure[source] = reached
        return {name: frozenset(value) for name, value in closure.items()}

    def affects(self, member: str) -> frozenset[str]:
        """Return ``member`` together with everything derived from it."""

        return self._affects.get(member, frozenset({member}))

    def recompute(
        self,
        values: dict[tuple[str, str], Any],
        subject: str,
        history: dict[tuple[str, str], tuple[Any, datetime]] | None = None,
        observed_at: datetime | None = None,
        sampled: str | None = None,
    ) -> None:
        """Refresh every derived member of ``subject`` in place.

        Called after a sample is committed and before conditions are read, so a
        condition never sees a derived value left over from the previous sample.

        ``history`` holds each member's value and instant at its previous
        sample, and is read here but written by the caller after the derived
        values are settled.
        """

        for item in self._ordered:
            key = (subject, item.name)
            arguments = [values.get((subject, source)) for source in item.inputs]
            if any(argument is None for argument in arguments):
                values.pop(key, None)
                continue
            if item.temporal:
                if sampled is not None and item.inputs[0] != sampled:
                    # A rate measures the interval between samples of its own
                    # input.  Recomputing it because a different member was
                    # sampled would divide by an interval that is not its own,
                    # and at a shared instant would divide by zero.
                    continue
                prior = None if history is None else history.get((subject, item.inputs[0]))
                if prior is None or observed_at is None:
                    # No second sample yet, so the quantity is undefined and
                    # the member is absent rather than zero.
                    values.pop(key, None)
                    continue
                previous_value, previous_at = prior
                arguments.extend(
                    [previous_value, (observed_at - previous_at).total_seconds()]
                )
            try:
                result = item.compute(*arguments)
            except (TypeError, ValueError, ZeroDivisionError) as error:
                raise DerivationError(
                    f"derivation {item.name!r} failed for {subject!r}: {error}"
                ) from error
            if result is None:
                values.pop(key, None)
            else:
                values[key] = result


def difference(name: str, left: str, right: str) -> Derivation:
    """``left - right``.  Expresses a comparison between two live signals."""

    return Derivation(name, (left, right), lambda a, b: a - b)


def ratio(name: str, numerator: str, denominator: str) -> Derivation:
    """``numerator / denominator``, undefined when the denominator is zero.

    This is what makes a derivative with respect to another signal expressible:
    change per metre of depth is ``ratio(rate(density), rate(depth))``, since
    both rates divide by the same elapsed time and it cancels. No machinery for
    non-temporal derivatives is needed.
    """

    def compute(above, below):
        if below == 0:
            return None
        return above / below

    return Derivation(name, (numerator, denominator), compute)


def rate_of_change(name: str, source: str) -> Derivation:
    """Change in ``source`` per second between consecutive samples.

    Undefined until a second sample exists, and undefined when two samples share
    an instant, in both cases by returning ``None`` rather than by guessing.
    """

    def compute(value, previous_value, elapsed):
        if elapsed <= 0:
            return None
        return (value - previous_value) / elapsed

    return Derivation(name, (source,), compute, temporal=True)
