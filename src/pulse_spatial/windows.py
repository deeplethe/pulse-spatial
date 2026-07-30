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


@dataclass(frozen=True, slots=True)
class WindowedAverage:
    """The time-weighted mean of a member over a moving window.

    This is the shape of every occupational exposure limit: an ACGIH TLV is an
    eight-hour time-weighted average and a STEL is a fifteen-minute one.

    The signal is sample-and-hold, so it is piecewise constant, and

        dA/dt = (x(t) - x(t - W)) / W

    is therefore piecewise constant too. The average is piecewise *linear*, with
    breakpoints at each sample instant and each sample instant plus the window.
    Between two breakpoints a threshold crossing is a linear equation with a
    closed-form root, so the crossing instant is scheduled rather than searched
    for. That technique is prior art in signal temporal logic monitoring, not an
    invention here; see ``docs/windowed-aggregates-design.md``.
    """

    name: str
    member: str
    window_seconds: float

    def __post_init__(self) -> None:
        if not self.name or not self.member:
            raise WindowError("A windowed average requires a name and a member")
        if self.name == self.member:
            raise WindowError(f"windowed average {self.name!r} averages itself")
        if self.window_seconds <= 0:
            raise WindowError(f"windowed average {self.name!r} needs a positive window")

    @property
    def window(self) -> timedelta:
        return timedelta(seconds=self.window_seconds)


@dataclass(frozen=True, slots=True)
class WindowedExtreme:
    """The greatest or least value a member held inside a moving window.

    Alarm configuration commonly compares a maximum against a minimum over an
    interval. Unlike a mean, an extreme of a held signal is piecewise constant:
    it steps up when a sample beats it and steps down only when the sample
    holding it leaves the window, and both instants are known in advance.
    """

    name: str
    member: str
    window_seconds: float
    greatest: bool

    def __post_init__(self) -> None:
        if not self.name or not self.member:
            raise WindowError("A windowed extreme requires a name and a member")
        if self.name == self.member:
            raise WindowError(f"windowed extreme {self.name!r} reads itself")
        if self.window_seconds <= 0:
            raise WindowError(f"windowed extreme {self.name!r} needs a positive window")

    @property
    def window(self) -> timedelta:
        return timedelta(seconds=self.window_seconds)


@dataclass(frozen=True, slots=True)
class RunningTotal:
    """The integral of a member since its first sample.

    Rule B1 compares accumulated hole fill against expected displacement, which
    is an accumulation with no window: it never forgets. That makes it simpler
    than a windowed aggregate rather than harder -- no history is retained, only
    a running figure and the instant it was last brought up to date.

    Between samples the held value is constant, so the total is a straight line
    and a threshold crossing is one division. No window means no expiry, so the
    only breakpoints are the samples themselves.
    """

    name: str
    member: str

    def __post_init__(self) -> None:
        if not self.name or not self.member:
            raise WindowError("A running total requires a name and a member")
        if self.name == self.member:
            raise WindowError(f"running total {self.name!r} totals itself")


def _held_over(
    samples: list[tuple[datetime, float]], window: timedelta, now: datetime
) -> list[float]:
    """Values in effect at any point of ``(now - window, now]``.

    The sample in effect when the window opens counts, because sample-and-hold
    means it was the value then even though it was taken earlier.
    """

    start = now - window
    ordered = sorted(samples, key=lambda item: item[0])
    held = [value for at, value in ordered if start < at <= now]
    covering = [value for at, value in ordered if at <= start]
    if covering:
        held.append(covering[-1])
    return held


def _mean_over(
    samples: list[tuple[datetime, float]], window: timedelta, now: datetime
) -> float | None:
    """Time-weighted mean of a held signal over ``(now - window, now]``.

    Undefined, and so ``None``, until the window is fully covered: reporting an
    eight-hour average after ten minutes of data would be a different quantity
    wearing the same name.
    """

    start = now - window
    covering = [item for item in samples if item[0] <= start]
    if not covering or not samples:
        return None
    total = 0.0
    # Walk the held segments that intersect the window.
    ordered = sorted(samples, key=lambda item: item[0])
    for index, (at, value) in enumerate(ordered):
        ends = ordered[index + 1][0] if index + 1 < len(ordered) else now
        segment_start = max(at, start)
        segment_end = min(ends, now)
        if segment_end <= segment_start:
            continue
        total += value * (segment_end - segment_start).total_seconds()
    return total / window.total_seconds()


class WindowSet:
    """The windowed aggregates of one model."""

    __slots__ = (
        "_counts",
        "_by_member",
        "_averages",
        "_averaged_member",
        "_extremes",
        "_extreme_member",
        "_totals",
        "_total_member",
    )

    def __init__(
        self,
        counts: Iterable[WindowedCount] = (),
        averages: Iterable[WindowedAverage] = (),
        extremes: Iterable[WindowedExtreme] = (),
        totals: Iterable[RunningTotal] = (),
    ) -> None:
        self._averages = tuple(averages)
        self._extremes = tuple(extremes)
        averaged: dict[str, list[WindowedAverage]] = {}
        for item in self._averages:
            averaged.setdefault(item.member, []).append(item)
        self._averaged_member = {key: tuple(value) for key, value in averaged.items()}
        extreme: dict[str, list[WindowedExtreme]] = {}
        for item in self._extremes:
            extreme.setdefault(item.member, []).append(item)
        self._extreme_member = {key: tuple(value) for key, value in extreme.items()}
        self._totals = tuple(totals)
        running: dict[str, list[RunningTotal]] = {}
        for item in self._totals:
            running.setdefault(item.member, []).append(item)
        self._total_member = {key: tuple(value) for key, value in running.items()}
        self._counts = tuple(counts)
        names = [
            item.name
            for item in (*self._counts, *self._averages, *self._extremes, *self._totals)
        ]
        if len(names) != len(set(names)):
            raise WindowError("windowed aggregate names must be unique")
        by_member: dict[str, list[WindowedCount]] = {}
        for item in self._counts:
            by_member.setdefault(item.member, []).append(item)
        self._by_member = {key: tuple(value) for key, value in by_member.items()}

    def __iter__(self):
        return iter((*self._counts, *self._averages, *self._extremes, *self._totals))

    def __len__(self) -> int:
        return (
            len(self._counts)
            + len(self._averages)
            + len(self._extremes)
            + len(self._totals)
        )

    @property
    def names(self) -> frozenset[str]:
        return frozenset(item.name for item in self)

    @property
    def averages(self) -> tuple[WindowedAverage, ...]:
        return self._averages

    def observing(self, member: str) -> tuple[WindowedCount, ...]:
        """Return the counts whose crossings come from ``member``."""

        return self._by_member.get(member, ())

    def averaging(self, member: str) -> tuple[WindowedAverage, ...]:
        return self._averaged_member.get(member, ())

    def extremes_of(self, member: str) -> tuple[WindowedExtreme, ...]:
        return self._extreme_member.get(member, ())

    def totals_of(self, member: str) -> tuple[RunningTotal, ...]:
        return self._total_member.get(member, ())

    @property
    def totals(self) -> tuple[RunningTotal, ...]:
        return self._totals

    def affects(self, member: str) -> frozenset[str]:
        """Return ``member`` together with the aggregates it feeds."""

        return frozenset(
            {
                member,
                *(item.name for item in self.observing(member)),
                *(item.name for item in self.averaging(member)),
                *(item.name for item in self.extremes_of(member)),
                *(item.name for item in self.totals_of(member)),
            }
        )

    def observe_value(
        self,
        samples: dict[tuple[str, str], list[tuple[datetime, float]]],
        subject: str,
        member: str,
        value: object,
        at: datetime,
    ) -> None:
        """Retain a sample for every average that reads ``member``."""

        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return
        for item in (*self.averaging(member), *self.extremes_of(member)):
            samples.setdefault((subject, item.member), []).append((at, float(value)))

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

    def refresh_averages(
        self,
        samples: dict[tuple[str, str], list[tuple[datetime, float]]],
        values: dict[tuple[str, str], object],
        now: datetime,
    ) -> None:
        """Recompute every average at ``now`` and discard samples it cannot need.

        A sample is needed while it still covers part of the window, so the last
        one at or before ``now - W`` is retained and older ones are dropped.
        """

        for item in self._extremes:
            for (subject, member), stamps in list(samples.items()):
                if member != item.member:
                    continue
                held = _held_over(stamps, item.window, now)
                key = (subject, item.name)
                if not held:
                    values.pop(key, None)
                else:
                    values[key] = max(held) if item.greatest else min(held)
        for item in self._averages:
            for (subject, member), stamps in list(samples.items()):
                if member != item.member:
                    continue
                mean = _mean_over(stamps, item.window, now)
                key = (subject, item.name)
                if mean is None:
                    values.pop(key, None)
                else:
                    values[key] = mean
                horizon = now - item.window
                covering = [index for index, (at, _) in enumerate(stamps) if at <= horizon]
                if len(covering) > 1:
                    samples[(subject, member)] = stamps[covering[-1] :]

    def average_breakpoints(
        self,
        samples: dict[tuple[str, str], list[tuple[datetime, float]]],
        after: datetime,
        until: datetime,
    ) -> tuple[datetime, ...]:
        """Instants where the average's slope changes.

        A sample entering the window and the same sample leaving it, both known
        as soon as the sample arrives.
        """

        instants: set[datetime] = set()
        for item in (*self._averages, *self._extremes):
            for (_, member), stamps in samples.items():
                if member != item.member:
                    continue
                for at, _ in stamps:
                    for candidate in (at, at + item.window):
                        if after < candidate <= until:
                            instants.add(candidate)
        return tuple(sorted(instants))

    def average_crossings(
        self,
        samples: dict[tuple[str, str], list[tuple[datetime, float]]],
        thresholds: dict[tuple[str, str], tuple[float, ...]],
        after: datetime,
        until: datetime,
    ) -> tuple[datetime, ...]:
        """Instants where an average meets a threshold, solved rather than searched.

        The average is linear between breakpoints, so evaluating it at the two
        ends of a segment and interpolating gives the exact root; no scanning
        and no resolution parameter are involved. The instant is then rounded to
        the clock's microsecond, which is a property of the clock type rather
        than a chosen step.
        """

        bounds = [after, *self.average_breakpoints(samples, after, until), until]
        instants: set[datetime] = set()
        for item in self._averages:
            for (subject, member), stamps in samples.items():
                if member != item.member:
                    continue
                levels = thresholds.get((subject, item.name), ())
                if not levels:
                    continue
                for start, end in zip(bounds, bounds[1:]):
                    if end <= start:
                        continue
                    low = _mean_over(stamps, item.window, start)
                    high = _mean_over(stamps, item.window, end)
                    if low is None or high is None or low == high:
                        continue
                    span = (end - start).total_seconds()
                    for level in levels:
                        if (low - level) * (high - level) >= 0:
                            continue
                        offset = span * (level - low) / (high - low)
                        instants.add(start + timedelta(seconds=offset))
        return tuple(sorted(instant for instant in instants if after < instant <= until))

    def accrue(
        self,
        values: dict[tuple[str, str], object],
        marks: dict[tuple[str, str], datetime],
        subject: str,
        now: datetime,
    ) -> None:
        """Bring every running total up to ``now`` at its currently held value.

        Called before a sample is committed, so the interval just ended is
        credited to the value that was actually held during it, not to the one
        replacing it.
        """

        for item in self._totals:
            held = values.get((subject, item.member))
            if not isinstance(held, (int, float)) or isinstance(held, bool):
                continue
            key = (subject, item.name)
            mark = marks.get(key)
            if mark is None:
                values.setdefault(key, 0.0)
                marks[key] = now
                continue
            if now <= mark:
                continue
            values[key] = float(values.get(key, 0.0)) + float(held) * (
                now - mark
            ).total_seconds()
            marks[key] = now

    def total_crossings(
        self,
        values: dict[tuple[str, str], object],
        marks: dict[tuple[str, str], datetime],
        thresholds: dict[tuple[str, str], tuple[float, ...]],
        after: datetime,
        until: datetime,
    ) -> tuple[datetime, ...]:
        """Instants at which a running total meets a threshold.

        The held value is constant over the interval, so the total is a straight
        line and the root is one division rather than a search.
        """

        instants: set[datetime] = set()
        for item in self._totals:
            for (subject, name), mark in marks.items():
                if name != item.name:
                    continue
                held = values.get((subject, item.member))
                if not isinstance(held, (int, float)) or isinstance(held, bool):
                    continue
                if held == 0:
                    continue
                start = float(values.get((subject, name), 0.0))
                for level in thresholds.get((subject, name), ()):
                    offset = (level - start) / float(held)
                    if offset <= 0:
                        continue
                    instant = max(mark, after) + timedelta(seconds=offset)
                    if after < instant <= until:
                        instants.add(instant)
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
