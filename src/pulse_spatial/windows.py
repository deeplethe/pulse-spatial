"""Counts of crossings inside a moving time window.

ANSI/ISA-18.2 defines a chattering alarm by transitions per minute, and a motor
rating limits starts "any time within a moving one hour period". Both count
*crossings*, not samples: how many times something entered a state, inside a
window that slides with the clock.

Such a count changes in two ways, and the second is what the joint clock did not
previously admit:

* a crossing adds an entry, which happens at a sample;
* an entry ages out of the window, which happens with no sample at all.

Both instants are known in advance -- an entry at ``t`` leaves at ``t + W`` --
so the value is piecewise constant with an enumerable set of breakpoints, and
the runtime schedules them exactly as it already schedules a monitor deadline.
No resolution parameter is introduced. See ``docs/windowed-aggregates-design.md``
for the surveyed alternatives and why a slide interval was rejected.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable


class WindowError(ValueError):
    """Raised for a malformed windowed aggregate."""


@dataclass(frozen=True, slots=True)
class WindowedCount:
    """How many crossings of one zone fall inside a moving window."""

    #: The member this count is published as.
    name: str
    #: The member whose crossings are counted.
    member: str
    #: The zone whose boundary is crossed.
    zone: str
    #: Count entries into the zone, or exits from it.
    entering: bool
    window_seconds: float

    def __post_init__(self) -> None:
        if not self.name or not self.member or not self.zone:
            raise WindowError("A windowed count requires a name, member, and zone")
        if self.name == self.member:
            raise WindowError(f"windowed count {self.name!r} counts itself")
        if self.window_seconds <= 0:
            raise WindowError(f"windowed count {self.name!r} needs a positive window")

    @property
    def window(self) -> timedelta:
        return timedelta(seconds=self.window_seconds)


class WindowSet:
    """The windowed counts of one model."""

    __slots__ = ("_counts", "_by_member")

    def __init__(self, counts: Iterable[WindowedCount] = ()) -> None:
        self._counts = tuple(counts)
        names = [item.name for item in self._counts]
        if len(names) != len(set(names)):
            raise WindowError("windowed count names must be unique")
        by_member: dict[str, list[WindowedCount]] = {}
        for item in self._counts:
            by_member.setdefault(item.member, []).append(item)
        self._by_member = {key: tuple(value) for key, value in by_member.items()}

    def __iter__(self):
        return iter(self._counts)

    def __len__(self) -> int:
        return len(self._counts)

    @property
    def names(self) -> frozenset[str]:
        return frozenset(item.name for item in self._counts)

    def observing(self, member: str) -> tuple[WindowedCount, ...]:
        """Return the counts whose crossings come from ``member``."""

        return self._by_member.get(member, ())

    def affects(self, member: str) -> frozenset[str]:
        """Return ``member`` together with the counts it feeds."""

        return frozenset({member, *(item.name for item in self.observing(member))})

    def record(
        self,
        entries: dict[tuple[str, str], list[datetime]],
        values: dict[tuple[str, str], object],
        subject: str,
        member: str,
        zone: str,
        entering: bool,
        at: datetime,
    ) -> None:
        """Note a crossing, updating every count that observes it."""

        for item in self.observing(member):
            if item.zone != zone or item.entering != entering:
                continue
            key = (subject, item.name)
            entries.setdefault(key, []).append(at)
            values[key] = len(entries[key])

    def expire(
        self,
        entries: dict[tuple[str, str], list[datetime]],
        values: dict[tuple[str, str], object],
        now: datetime,
    ) -> frozenset[tuple[str, str]]:
        """Drop entries that have left their window.

        Returns the slots whose value changed, so the caller can restrict the
        lifecycle to conditions that could actually have flipped.
        """

        changed: set[tuple[str, str]] = set()
        for count in self._counts:
            horizon = now - count.window
            for (subject, name), stamps in entries.items():
                if name != count.name:
                    continue
                kept = [stamp for stamp in stamps if stamp > horizon]
                if len(kept) == len(stamps):
                    continue
                entries[(subject, name)] = kept
                values[(subject, name)] = len(kept)
                changed.add((subject, name))
        return frozenset(changed)

    def breakpoints(
        self,
        entries: dict[tuple[str, str], list[datetime]],
        after: datetime,
        until: datetime,
    ) -> tuple[datetime, ...]:
        """Return the instants in ``(after, until]`` where a count steps down.

        An entry recorded at ``t`` leaves its window at ``t + W``, so the whole
        schedule is known as soon as the entry is made. This is what replaces a
        periodic re-evaluation.
        """

        instants: set[datetime] = set()
        for count in self._counts:
            for (_, name), stamps in entries.items():
                if name != count.name:
                    continue
                for stamp in stamps:
                    leaves = stamp + count.window
                    if after < leaves <= until:
                        instants.add(leaves)
        return tuple(sorted(instants))

    def initial_values(self, subjects: Iterable[str]) -> dict[tuple[str, str], object]:
        """A count with no crossings yet is zero, not absent.

        Unlike a rate, which is undefined before its second sample, a count of
        nothing is a defined quantity, so a zone over it reads correctly from
        the start.
        """

        return {
            (subject, count.name): 0
            for subject in subjects
            for count in self._counts
        }
