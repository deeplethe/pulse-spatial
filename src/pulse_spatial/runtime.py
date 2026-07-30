"""Deterministic geofence event and scenario runtime."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Iterable

from .conditions import Condition, crossing_condition
from .domains import CROSSING_PREDICATE, Interval, domain_for_value, membership
from .geometry import Point
from .model import POSITION_ROLE, STATE_ROLE, SpatialWorld


class EventKind(str, Enum):
    ENTERS = "enters"
    LEAVES = "leaves"


@dataclass(frozen=True, slots=True)
class GeofenceEvent:
    kind: EventKind
    subject: str
    region: str


@dataclass(frozen=True, slots=True)
class GeofenceRule:
    name: str
    kind: EventKind
    subject: str
    region: str
    from_state: str
    to_state: str
    minimum_duration_seconds: float | None = None
    #: A conjunction over several signals.  When absent the rule stands for the
    #: single-atom condition that ``kind`` and ``region`` already denote, which
    #: is why omitting it reproduces the previous behaviour exactly.
    condition: Condition | None = None
    #: The state member this rule writes.  When absent it writes whichever
    #: member holds the subject's state role, which is what every rule did
    #: before an entity could carry more than one state machine.
    state_member: str | None = None

    def __post_init__(self) -> None:
        if (
            self.minimum_duration_seconds is not None
            and self.minimum_duration_seconds <= 0
        ):
            raise ValueError("Rule duration must be positive")


@dataclass(frozen=True, slots=True)
class SustainedEventSpec:
    name: str
    kind: EventKind
    subject: str
    region: str
    duration_seconds: float

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Sustained event name is required")
        if self.duration_seconds <= 0:
            raise ValueError("Sustained event duration must be positive")


@dataclass(frozen=True, slots=True)
class SustainedGeofenceEvent:
    specification: str
    kind: EventKind
    subject: str
    region: str
    started_at: datetime
    effective_at: datetime
    emitted_at: datetime
    duration_seconds: float


@dataclass(frozen=True, slots=True)
class TemporalStepResult:
    observed_at: datetime
    instantaneous: tuple[GeofenceEvent, ...]
    sustained: tuple[SustainedGeofenceEvent, ...]


@dataclass(frozen=True, slots=True)
class _PendingSustainedEvent:
    specification: SustainedEventSpec
    started_at: datetime
    rule: GeofenceRule | None = None


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    world: SpatialWorld
    events: tuple[GeofenceEvent | SustainedGeofenceEvent, ...]


def _state_slot(world: SpatialWorld, rule: GeofenceRule) -> tuple[str, str]:
    """The ``(subject, member)`` a rule's transition reads and writes."""

    member = rule.state_member or world.member_for_role(rule.subject, STATE_ROLE)
    return (rule.subject, member)


def _condition_for(
    world: SpatialWorld,
    declared: Condition | None,
    subject: str,
    kind: EventKind,
    region: str,
) -> Condition:
    """Return a rule's condition, deriving the legacy single-atom one if absent.

    The derived condition observes whichever member holds the subject's
    position, so a rule written before zones existed keeps its meaning.
    """

    if declared is not None:
        return declared
    zone = world.zones.get(region)
    member = (
        world.member_for_zone(subject, zone)
        if zone is not None
        else world.member_for_role(subject, POSITION_ROLE)
    )
    return crossing_condition(member, region, kind is EventKind.ENTERS)


class SpatialRuntime:
    def __init__(
        self,
        world: SpatialWorld,
        rules: Iterable[GeofenceRule] = (),
        declared_subjects: Iterable[str] | None = None,
        sample_time: datetime | None = None,
    ) -> None:
        self.world = world
        self.rules = tuple(rules)
        #: Supplied by the temporal runtime so a rate can measure its interval.
        self._sample_time = sample_time
        self.declared_subjects = (
            None if declared_subjects is None else frozenset(declared_subjects)
        )
        if any(rule.minimum_duration_seconds is not None for rule in self.rules):
            raise ValueError(
                "Duration-qualified rules require TemporalSpatialRuntime"
            )

    def condition_for_rule(self, rule: GeofenceRule) -> Condition:
        return _condition_for(self.world, rule.condition, rule.subject, rule.kind, rule.region)

    def move(self, subject: str, target: Point) -> tuple[GeofenceEvent, ...]:
        """Update the subject's position role.  Kept for spatial callers."""

        return self.update(
            subject, self.world.member_for_role(subject, POSITION_ROLE), target
        )

    def _touches(
        self, condition: Condition, owner: str, subject: str, member: str
    ) -> bool:
        """Whether sampling ``(subject, member)`` can change ``condition``.

        ``owner`` is the rule's own subject; the condition may read others
        through relations. Sampling also refreshes everything derived from the
        member, so the closure is checked rather than the member alone.
        """

        slots = condition.reads(self.world, owner)
        return any(
            (subject, name) in slots for name in self.world.affects(member)
        )

    def update(self, subject: str, member: str, target: object) -> tuple[GeofenceEvent, ...]:
        """Sample one signal and derive the crossings it causes.

        Only zones observing ``member`` can change their membership bit, so the
        scan is restricted to those.  Every other signal keeps its held value.
        """

        if self.declared_subjects is not None and subject not in self.declared_subjects:
            raise ValueError(f"Unknown declared subject: {subject!r}")
        source = self.world.values.get((subject, member))
        if source is None:
            self.world.commit_sample(subject, member, target, self._sample_time)
            return ()
        domain = domain_for_value(source)
        domain.require_compatible_update(subject, source, target)

        # Condition values are read before the sample is committed, so that a
        # flip is measured against the state this sample replaces.
        # A rule is no longer restricted to its own subject's samples: through
        # a relation its condition may read another object's member.
        affected = [
            rule
            for rule in self.rules
            if self._touches(
                self.condition_for_rule(rule), rule.subject, subject, member
            )
        ]
        before = {
            rule.name: self.condition_for_rule(rule).evaluate(self.world, rule.subject)
            for rule in affected
        }

        events: list[GeofenceEvent] = []
        for zone_name, zone in self.world.zones.items():
            if self.world.member_for_zone(subject, zone) != member:
                continue
            if not domain.zone_applies(source, zone.spec):
                continue
            # A stateful zone remembers where the value came from, so the bit is
            # carried forward rather than recomputed from scratch each sample.
            held = self.world.held_bit(subject, member, zone_name)
            was_inside = (
                held
                if held is not None
                else membership(source, zone.spec, CROSSING_PREDICATE)
            )
            is_inside = membership(
                target, zone.spec, CROSSING_PREDICATE, was_inside
            )
            if isinstance(zone.spec, Interval) and zone.spec.stateful:
                self.world.hold_bit(subject, member, zone_name, is_inside)
            if not was_inside and is_inside:
                events.append(GeofenceEvent(EventKind.ENTERS, subject, zone_name))
            elif was_inside and not is_inside:
                events.append(GeofenceEvent(EventKind.LEAVES, subject, zone_name))

        if self.world.windows.totals and self._sample_time is not None:
            # Credit the interval just ended to the value held during it.
            self.world.windows.accrue(
                self.world.values, self.world.total_marks, subject, self._sample_time
            )
        self.world.commit_sample(subject, member, target, self._sample_time)
        if self.world.windows and self._sample_time is not None:
            # Every member the sample reaches is offered, not just the sampled
            # one, so an average may read a derived member such as a rate.
            for name in self.world.affects(member):
                value = self.world.values.get((subject, name))
                if value is not None:
                    self.world.windows.observe_value(
                        self.world.window_samples,
                        subject,
                        name,
                        value,
                        self._sample_time,
                    )
            self.world.windows.refresh_averages(
                self.world.window_samples, self.world.values, self._sample_time
            )
            self.world.resettle(subject)
            # A crossing is what a windowed count counts, so it is recorded
            # here, after the sample is committed and before conditions read.
            for event in events:
                self.world.windows.record(
                    self.world.window_entries,
                    self.world.values,
                    event.subject,
                    member,
                    event.region,
                    event.kind is EventKind.ENTERS,
                    self._sample_time,
                )
        # Every condition is re-read once, before any rule writes, matching the
        # previous contract in which the triggering events were computed once.
        after = {
            rule.name: self.condition_for_rule(rule).evaluate(self.world, rule.subject)
            for rule in affected
        }
        for rule in affected:
            if self.world.values.get(_state_slot(self.world, rule)) != rule.from_state:
                continue
            if not before[rule.name] and after[rule.name]:
                self.world.values[_state_slot(self.world, rule)] = rule.to_state
        return tuple(events)

    def scenario(self, moves: Iterable[tuple[str, Point]]) -> ScenarioResult:
        scenario_world = self.world.clone()
        scenario_runtime = SpatialRuntime(
            scenario_world,
            self.rules,
            self.declared_subjects,
        )
        events = tuple(
            event
            for subject, target in moves
            for event in scenario_runtime.move(subject, target)
        )
        return ScenarioResult(scenario_world, events)


def _require_aware(value: datetime, label: str) -> None:
    if value.utcoffset() is None:
        raise ValueError(f"{label} must include a UTC offset")


class TemporalSpatialRuntime:
    """Discrete-time geofence runtime with sample-and-hold duration semantics.

    A duration-qualified rule is eligible at a sampled crossing only when its
    source-state guard holds in the pre-crossing state.  Monitor cancellation
    and creation happen before instantaneous rules are applied, matching the
    Core MOVE rule.  The guard is checked again at the deadline before the
    attached state transition is applied.  The sustained event itself is
    emitted once an eligible monitor survives to its deadline.
    """

    def __init__(
        self,
        world: SpatialWorld,
        initial_time: datetime,
        rules: Iterable[GeofenceRule] = (),
        sustained_events: Iterable[SustainedEventSpec] = (),
        declared_subjects: Iterable[str] | None = None,
    ) -> None:
        _require_aware(initial_time, "Initial time")
        self.world = world
        self.current_time = initial_time
        self.rules = tuple(rules)
        self.declared_subjects = (
            None if declared_subjects is None else frozenset(declared_subjects)
        )
        self._declared_sustained_events = tuple(sustained_events)
        self.immediate_rules = tuple(
            rule for rule in self.rules if rule.minimum_duration_seconds is None
        )
        rule_specs = tuple(
            SustainedEventSpec(
                rule.name,
                rule.kind,
                rule.subject,
                rule.region,
                float(rule.minimum_duration_seconds),
            )
            for rule in self.rules
            if rule.minimum_duration_seconds is not None
        )
        self.specifications = (*self._declared_sustained_events, *rule_specs)
        names = [specification.name for specification in self.specifications]
        if len(names) != len(set(names)):
            raise ValueError("Sustained event names must be unique")
        # Names identify compiler-grounded specifications (for example,
        # ``Rule@subject``), while declaration rank is the alpha-invariant
        # tie-breaker for monitors with the same deadline.
        self._specification_rank = {
            specification.name: rank
            for rank, specification in enumerate(self.specifications)
        }
        rules_by_name = {
            rule.name: rule
            for rule in self.rules
            if rule.minimum_duration_seconds is not None
        }
        self._rules_by_specification = rules_by_name
        self._pending: dict[str, _PendingSustainedEvent] = {}

    def _touches(
        self, condition: Condition, owner: str, subject: str, member: str
    ) -> bool:
        slots = condition.reads(self.world, owner)
        return any(
            (subject, name) in slots for name in self.world.affects(member)
        )

    def condition_for_rule(self, rule: GeofenceRule) -> Condition:
        return _condition_for(
            self.world, rule.condition, rule.subject, rule.kind, rule.region
        )

    def condition_for_specification(
        self, specification: SustainedEventSpec
    ) -> Condition:
        rule = self._rules_by_specification.get(specification.name)
        declared = rule.condition if rule is not None else None
        return _condition_for(
            self.world,
            declared,
            specification.subject,
            specification.kind,
            specification.region,
        )

    def clone(self) -> "TemporalSpatialRuntime":
        """Return an isolated copy of the complete temporal configuration."""

        branch = TemporalSpatialRuntime(
            self.world.clone(),
            self.current_time,
            self.rules,
            self._declared_sustained_events,
            self.declared_subjects,
        )
        branch._pending = dict(self._pending)
        return branch

    @property
    def pending_count(self) -> int:
        """Return the number of live duration monitors."""

        return len(self._pending)

    def advance_to(self, target_time: datetime) -> tuple[SustainedGeofenceEvent, ...]:
        _require_aware(target_time, "Target time")
        if target_time < self.current_time:
            raise ValueError("Temporal runtime cannot move backwards")
        if not self.world.windows:
            return self._advance_step(target_time)
        # With windowed counts a condition can flip with no sample at all, when
        # an entry leaves its window.  Those instants are known in advance, so
        # the advance walks a finite schedule rather than re-evaluating
        # continuously or on a tick.
        emitted: list[SustainedGeofenceEvent] = []
        for instant in self._window_schedule(target_time):
            emitted.extend(self._advance_step(instant))
            self._settle_windows(instant)
        emitted.extend(self._advance_step(target_time))
        self._settle_windows(target_time)
        return tuple(emitted)

    def _average_thresholds(self) -> dict[tuple[str, str], tuple[float, ...]]:
        """The levels an average has to be watched against.

        Only a zone boundary can flip a condition, so those are the only roots
        worth solving for.
        """

        levels: dict[tuple[str, str], list[float]] = {}
        averaged = {
            item.name
            for item in (
                *self.world.windows.averages,
                *self.world.windows.totals,
            )
        }
        for zone in self.world.zones.values():
            if zone.member not in averaged or not isinstance(zone.spec, Interval):
                continue
            for subject, member in self.world.values:
                if member != zone.member:
                    continue
                levels.setdefault((subject, zone.member), []).extend(
                    (zone.spec.minimum, zone.spec.maximum)
                )
        return {key: tuple(sorted(set(value))) for key, value in levels.items()}

    def _window_schedule(self, target_time: datetime) -> tuple[datetime, ...]:
        """Every instant in ``(now, target]`` at which a window can flip a bit.

        Count expiries, the breakpoints where an average changes slope, and the
        solved instants at which an average meets a zone boundary. All are known
        in advance, so the advance walks a finite list rather than sampling time.
        """

        windows = self.world.windows
        instants = set(
            windows.breakpoints(
                self.world.window_entries, self.current_time, target_time
            )
        )
        instants |= set(
            windows.average_breakpoints(
                self.world.window_samples, self.current_time, target_time
            )
        )
        instants |= set(
            windows.total_crossings(
                self.world.values,
                self.world.total_marks,
                self._average_thresholds(),
                self.current_time,
                target_time,
            )
        )
        instants |= set(
            windows.average_crossings(
                self.world.window_samples,
                self._average_thresholds(),
                self.current_time,
                target_time,
            )
        )
        return tuple(sorted(instants))

    def _settle_windows(self, instant: datetime) -> None:
        """Expire counts at ``instant`` and run the lifecycle they may flip.

        The per-sample order is reused with the sample omitted: conditions are
        read before and after, then cancellation precedes creation, then
        immediate rules.  There is one ordering contract, not two.
        """

        watched = [
            (item, self.condition_for_specification(item))
            for item in self.specifications
        ]
        immediate = [(rule, self.condition_for_rule(rule)) for rule in self.immediate_rules]
        before = {
            item.name: condition.evaluate(self.world, item.subject)
            for item, condition in watched
        }
        before_immediate = [
            condition.evaluate(self.world, rule.subject) for rule, condition in immediate
        ]
        changed = set(
            self.world.windows.expire(
                self.world.window_entries, self.world.values, instant
            )
        )
        # Every aggregate is compared, not only the averages: a total or an
        # extreme moving is just as capable of flipping a condition.
        aggregates = self.world.windows.names
        previous = {
            key: value
            for key, value in self.world.values.items()
            if key[1] in aggregates
        }
        for owner in {key[0] for key in self.world.total_marks}:
            self.world.windows.accrue(
                self.world.values, self.world.total_marks, owner, instant
            )
        self.world.windows.refresh_averages(
            self.world.window_samples, self.world.values, instant
        )
        for owner in {key[0] for key in self.world.window_samples} | {
            key[0] for key in self.world.total_marks
        }:
            self.world.resettle(owner)
        changed |= {
            key
            for key in set(previous) | set(self.world.values)
            if key[1] in aggregates
            and previous.get(key) != self.world.values.get(key)
        }
        if not changed:
            return
        after = {
            item.name: condition.evaluate(self.world, item.subject)
            for item, condition in watched
        }
        for item, _ in watched:
            if before[item.name] and not after[item.name]:
                self._pending.pop(item.name, None)
        for item, _ in watched:
            if before[item.name] or not after[item.name]:
                continue
            rule = self._rules_by_specification.get(item.name)
            if rule is not None and self.world.values.get(_state_slot(self.world, rule)) != rule.from_state:
                continue
            self._pending[item.name] = _PendingSustainedEvent(item, instant, rule)
        after_immediate = [
            condition.evaluate(self.world, rule.subject) for rule, condition in immediate
        ]
        for position, (rule, _) in enumerate(immediate):
            if self.world.values.get(_state_slot(self.world, rule)) != rule.from_state:
                continue
            if not before_immediate[position] and after_immediate[position]:
                self.world.values[_state_slot(self.world, rule)] = rule.to_state

    def _advance_step(self, target_time: datetime) -> tuple[SustainedGeofenceEvent, ...]:
        due = sorted(
            (
                pending
                for pending in self._pending.values()
                if pending.started_at
                + timedelta(seconds=pending.specification.duration_seconds)
                <= target_time
            ),
            key=lambda pending: (
                pending.started_at
                + timedelta(seconds=pending.specification.duration_seconds),
                self._specification_rank[pending.specification.name],
            ),
        )
        emitted: list[SustainedGeofenceEvent] = []
        for pending in due:
            specification = pending.specification
            effective_at = pending.started_at + timedelta(
                seconds=specification.duration_seconds
            )
            event = SustainedGeofenceEvent(
                specification.name,
                specification.kind,
                specification.subject,
                specification.region,
                pending.started_at,
                effective_at,
                target_time,
                specification.duration_seconds,
            )
            emitted.append(event)
            if (
                pending.rule is not None
                and self.world.values.get(_state_slot(self.world, pending.rule))
                == pending.rule.from_state
            ):
                self.world.values[_state_slot(self.world, pending.rule)] = pending.rule.to_state
            del self._pending[specification.name]
        self.current_time = target_time
        return tuple(emitted)

    def move_at(
        self,
        subject: str,
        target: Point,
        observed_at: datetime,
    ) -> TemporalStepResult:
        """Sample the subject's position role.  Kept for spatial callers."""

        return self.update_at(
            subject,
            self.world.member_for_role(subject, POSITION_ROLE),
            target,
            observed_at,
        )

    def update_at(
        self,
        subject: str,
        member: str,
        target: object,
        observed_at: datetime,
    ) -> TemporalStepResult:
        """Sample one signal at a point in time.

        The monitor lifecycle below is written against membership bits only, so
        it is identical whichever domain produced the crossing.
        """

        _require_aware(observed_at, "Observation time")
        if self.declared_subjects is not None and subject not in self.declared_subjects:
            raise ValueError(f"Unknown declared subject: {subject!r}")
        if observed_at < self.current_time:
            raise ValueError("Temporal runtime cannot move backwards")
        source = self.world.values.get((subject, member))
        if source is not None:
            domain_for_value(source).require_compatible_update(subject, source, target)
        sustained = self.advance_to(observed_at)

        # Only conditions mentioning the sampled member can flip; every other
        # signal holds its last value, so its conditions keep their truth.
        # Rules are not restricted to their own subject's samples: through a
        # relation a condition may read another object's member.
        watched = [
            (specification, self.condition_for_specification(specification))
            for specification in self.specifications
            if self._touches(
                self.condition_for_specification(specification),
                specification.subject,
                subject,
                member,
            )
        ]
        immediate = [
            (rule, self.condition_for_rule(rule))
            for rule in self.immediate_rules
            if self._touches(
                self.condition_for_rule(rule), rule.subject, subject, member
            )
        ]
        before = {
            specification.name: condition.evaluate(self.world, specification.subject)
            for specification, condition in watched
        }
        before_immediate = [
            condition.evaluate(self.world, rule.subject) for rule, condition in immediate
        ]

        # Detect and commit the sampled crossing without applying state rules.
        # Monitor eligibility is intentionally evaluated against the state at
        # the crossing, before any instantaneous rule triggered by the same
        # sample mutates it.  This ordering is part of the language contract.
        instantaneous = SpatialRuntime(
            self.world,
            declared_subjects=self.declared_subjects,
            sample_time=observed_at,
        ).update(subject, member, target)

        after = {
            specification.name: condition.evaluate(self.world, specification.subject)
            for specification, condition in watched
        }
        # Cancellation precedes creation, so a condition that flips false is
        # never left holding a monitor from an earlier flip.
        for specification, _ in watched:
            if before[specification.name] and not after[specification.name]:
                self._pending.pop(specification.name, None)
        for specification, _ in watched:
            if before[specification.name] or not after[specification.name]:
                continue
            rule = self._rules_by_specification.get(specification.name)
            if rule is not None and self.world.values.get(_state_slot(self.world, rule)) != rule.from_state:
                continue
            self._pending[specification.name] = _PendingSustainedEvent(
                specification,
                observed_at,
                rule,
            )

        # Instantaneous rules run only after monitor reconciliation.  Their
        # conditions are read once, before any of them writes, matching the
        # previous contract in which the triggering events were computed once.
        after_immediate = [
            condition.evaluate(self.world, rule.subject) for rule, condition in immediate
        ]
        for position, (rule, _) in enumerate(immediate):
            if self.world.values.get(_state_slot(self.world, rule)) != rule.from_state:
                continue
            if not before_immediate[position] and after_immediate[position]:
                self.world.values[_state_slot(self.world, rule)] = rule.to_state
        return TemporalStepResult(observed_at, instantaneous, sustained)
