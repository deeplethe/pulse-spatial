"""Bounded reordering in front of the event-time runtime.

`TemporalSpatialRuntime` refuses to move backwards, which is right: its
determinism is defined over an ordered sample sequence, and letting a late
sample rewrite settled history would break replay. But a real GPS or IoT feed
delivers samples out of order, so refusing them outright makes the runtime
unusable rather than careful.

The separation this module draws is between *arrival* order and *event* order.
Samples may arrive in any order; a watermark and a bounded buffer restore event
order before anything reaches the runtime. The runtime's semantics are
untouched.

The guarantee is arrival-order independence: for a conflict-free stream whose
reordering stays inside the lateness bound, the released sample order, the
emitted events, and the final state are identical for every arrival
permutation. `tests/test_streaming.py` checks this exhaustively over all
permutations of a fixed stream rather than asserting it.

Two situations are refused rather than resolved, because no answer to either is
deterministic:

* a sample older than the watermark has missed its place in the order, and is
  handled by the declared `LatePolicy` instead of silently reordering history;
* two samples for the same subject, member, and instant conflict, since their
  relative order is exactly what arrival order would decide.

Recomputing settled history to absorb a late sample is out of scope. It would
make the trace a function of arrival order, which is the property this module
exists to remove.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Iterable

from .runtime import TemporalSpatialRuntime, TemporalStepResult


class LatePolicy(str, Enum):
    """What to do with a sample that arrives below the watermark."""

    #: Raise. The stream is contractually in-order within the bound, so a late
    #: sample is a defect worth surfacing.
    REJECT = "reject"
    #: Discard and count. Suitable when the feed is known to be lossy and a
    #: stale reading is worth less than a halt.
    DROP = "drop"


class LateSampleError(ValueError):
    """Raised under `LatePolicy.REJECT` for a sample below the watermark."""


class StreamConflictError(ValueError):
    """Raised when two samples share a subject, member, and instant.

    Their relative order is undetermined by the stream itself, so accepting
    both would make the result depend on arrival order.
    """


@dataclass(frozen=True, slots=True)
class Sample:
    subject: str
    member: str
    value: Any
    observed_at: datetime

    def __post_init__(self) -> None:
        if self.observed_at.utcoffset() is None:
            raise ValueError("Sample time must include a UTC offset")

    @property
    def order_key(self) -> tuple[datetime, str, str]:
        """The total order releases samples in.

        It mentions no arrival information, which is what makes the released
        order a function of the sample set alone.
        """

        return (self.observed_at, self.subject, self.member)


@dataclass(frozen=True, slots=True)
class StreamStats:
    offered: int
    released: int
    buffered: int
    dropped_late: int


class StreamingRuntime:
    """Accept samples in any order and feed the runtime in event order."""

    __slots__ = (
        "_runtime",
        "_lateness",
        "_policy",
        "_buffer",
        "_pending_keys",
        "_recent_keys",
        "_high_water",
        "_offered",
        "_released",
        "_dropped",
    )

    def __init__(
        self,
        runtime: TemporalSpatialRuntime,
        allowed_lateness_seconds: float,
        late_policy: LatePolicy = LatePolicy.REJECT,
    ) -> None:
        if allowed_lateness_seconds < 0:
            raise ValueError("Allowed lateness cannot be negative")
        self._runtime = runtime
        self._lateness = timedelta(seconds=allowed_lateness_seconds)
        self._policy = LatePolicy(late_policy)
        self._buffer: list[Sample] = []
        self._pending_keys: set[tuple[datetime, str, str]] = set()
        # Keys already released but still inside the reordering window. Beyond
        # it a repeat is late anyway, so this stays bounded by the lateness.
        self._recent_keys: list[tuple[datetime, str, str]] = []
        self._high_water: datetime | None = None
        self._offered = 0
        self._released = 0
        self._dropped = 0

    @property
    def runtime(self) -> TemporalSpatialRuntime:
        return self._runtime

    @property
    def watermark(self) -> datetime | None:
        """Samples at or before this instant are ready to release.

        `None` until the first sample arrives, since no bound is known yet.
        """

        if self._high_water is None:
            return None
        return self._high_water - self._lateness

    @property
    def stats(self) -> StreamStats:
        return StreamStats(
            offered=self._offered,
            released=self._released,
            buffered=len(self._buffer),
            dropped_late=self._dropped,
        )

    def offer(self, *samples: Sample) -> tuple[TemporalStepResult, ...]:
        """Admit samples and release whatever the watermark now covers."""

        for sample in samples:
            self._offered += 1
            watermark = self.watermark
            if watermark is not None and sample.observed_at < watermark:
                if self._policy is LatePolicy.REJECT:
                    raise LateSampleError(
                        f"sample for {sample.subject}.{sample.member} at "
                        f"{sample.observed_at.isoformat()} is behind the watermark "
                        f"{watermark.isoformat()}"
                    )
                self._dropped += 1
                continue
            # Detect a repeat at admission rather than at release, so it is
            # caught whether or not its twin has already been consumed.
            if sample.order_key in self._pending_keys or sample.order_key in self._recent_keys:
                raise StreamConflictError(
                    f"two samples for {sample.subject}.{sample.member} at "
                    f"{sample.observed_at.isoformat()}"
                )
            self._buffer.append(sample)
            self._pending_keys.add(sample.order_key)
            if self._high_water is None or sample.observed_at > self._high_water:
                self._high_water = sample.observed_at
        return self._release(self.watermark)

    def offer_all(self, samples: Iterable[Sample]) -> tuple[TemporalStepResult, ...]:
        return self.offer(*samples)

    def flush(self) -> tuple[TemporalStepResult, ...]:
        """Release every buffered sample, ending the stream."""

        return self._release(None)

    def _release(self, boundary: datetime | None) -> tuple[TemporalStepResult, ...]:
        if not self._buffer:
            return ()
        if boundary is None:
            ready = sorted(self._buffer, key=lambda item: item.order_key)
            self._buffer = []
        else:
            ready = sorted(
                (item for item in self._buffer if item.observed_at <= boundary),
                key=lambda item: item.order_key,
            )
            if not ready:
                return ()
            held = [item for item in self._buffer if item.observed_at > boundary]
            self._buffer = held
        steps = []
        for sample in ready:
            steps.append(
                self._runtime.update_at(
                    sample.subject, sample.member, sample.value, sample.observed_at
                )
            )
            self._pending_keys.discard(sample.order_key)
            self._recent_keys.append(sample.order_key)
            self._released += 1
        watermark = self.watermark
        if watermark is not None:
            self._recent_keys = [
                key for key in self._recent_keys if key[0] >= watermark
            ]
        return tuple(steps)
