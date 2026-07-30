"""Role-aware records and authoritative world state.

The authoritative store is keyed by ``(subject, member)`` so that one object can
carry several typed signals.  ``positions`` and ``states`` remain available as
live views over that store: they resolve the member currently bound to the
position role and the state role for each subject.  Existing callers keep their
read, write, iteration, and equality behaviour, while the store itself no longer
assumes that a subject has exactly one position and exactly one state.
"""

from __future__ import annotations

from collections.abc import Iterator, MutableMapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .derived import DerivationSet
from .domains import (
    PREDICATE_COVERED_BY,
    PREDICATE_INSIDE,
    domain_for_zone,
    membership,
)
from .geometry import Point, Polygon
from .windows import WindowSet

#: Role names.  A role is a language-level position ("the spatial signal of this
#: object") that a concrete member name is bound to at compile time.
POSITION_ROLE = "position"
STATE_ROLE = "state"


@dataclass(frozen=True, slots=True)
class LocationObservation:
    """Evidence about one member.

    The name predates observations of anything but a position and is kept so
    that existing callers and recorded results are undisturbed; the value may
    now be a scalar. ``accuracy_m`` stays metres and therefore stays specific to
    positions -- the compiler refuses it on a scalar observation rather than
    reinterpreting the unit.
    """

    subject: str
    value: Any
    observed_at: datetime
    source: str
    confidence: float | None = None
    accuracy_m: float | None = None
    property_name: str = "position"

    def __post_init__(self) -> None:
        if not self.subject or not self.source or not self.property_name:
            raise ValueError(
                "Observation subject, source, and property name are required"
            )
        if self.observed_at.utcoffset() is None:
            raise ValueError("Observation time must include a UTC offset")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("Observation confidence must be between 0 and 1")
        if self.accuracy_m is not None and self.accuracy_m < 0:
            raise ValueError("Observation accuracy cannot be negative")


@dataclass(frozen=True, slots=True)
class Link:
    """A relation to another instance.

    Wrapped rather than stored as a bare identifier so that no value domain
    claims it: a relation target is a name, but it is not a categorical state
    value and must not be mistaken for one by `domain_for_value`.
    """

    target: str

    def __str__(self) -> str:
        return self.target


@dataclass(frozen=True, slots=True)
class Zone:
    """A named region of one signal's value space.

    ``member`` is the signal the zone observes.  ``None`` means the subject's
    position role, which is how a legacy ``region`` declaration behaves: it
    applies to every subject that carries a comparable position.
    """

    name: str
    spec: Any
    member: str | None = None

    @property
    def domain(self) -> Any:
        return domain_for_zone(self.spec)


class _SpecView(MutableMapping):
    """Live name-keyed view over the zone specs of one domain."""

    __slots__ = ("_world", "_domain_name")

    def __init__(self, world: "SpatialWorld", domain_name: str) -> None:
        self._world = world
        self._domain_name = domain_name

    def _owned(self, zone: Zone) -> bool:
        try:
            return zone.domain.name == self._domain_name
        except Exception:
            return False

    def __getitem__(self, name: str) -> Any:
        zone = self._world.zones.get(name)
        if zone is None or not self._owned(zone):
            raise KeyError(name)
        return zone.spec

    def __setitem__(self, name: str, spec: Any) -> None:
        existing = self._world.zones.get(name)
        member = existing.member if existing is not None else None
        self._world.zones[name] = Zone(name, spec, member)

    def __delitem__(self, name: str) -> None:
        zone = self._world.zones.get(name)
        if zone is None or not self._owned(zone):
            raise KeyError(name)
        del self._world.zones[name]

    def __iter__(self) -> Iterator[str]:
        return iter(
            [name for name, zone in self._world.zones.items() if self._owned(zone)]
        )

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __repr__(self) -> str:
        return repr(dict(self))


@dataclass(frozen=True, slots=True)
class SpatialViolation:
    constraint: str
    subject: str
    region: str
    message: str


@dataclass(frozen=True, slots=True)
class GeofenceConstraint:
    name: str
    subject: str
    region: str
    predicate: str = PREDICATE_INSIDE
    while_state: str | None = None
    property_name: str = "position"

    def evaluate(self, world: "SpatialWorld") -> tuple[SpatialViolation, ...]:
        if self.while_state is not None and world.states.get(self.subject) != self.while_state:
            return ()
        # The constraint reads the member it was compiled against, which is the
        # position member for a region and the observed member for a zone.
        key = (self.subject, self.property_name)
        if key not in world.values:
            # Reported rather than skipped: a constraint that cannot be
            # evaluated is not a constraint that holds.  A windowed average is
            # undefined until its window is covered, so a model carrying one
            # reports this until then, which is the intended reading.
            return (
                SpatialViolation(
                    self.name,
                    self.subject,
                    self.region,
                    f"{self.property_name} has no value to check",
                ),
            )
        zone = world.zones.get(self.region)
        if zone is None:
            return (
                SpatialViolation(self.name, self.subject, self.region, "region is missing"),
            )

        if self.predicate not in {PREDICATE_INSIDE, PREDICATE_COVERED_BY}:
            raise ValueError(f"Unsupported spatial predicate: {self.predicate}")
        if membership(world.values[key], zone.spec, self.predicate):
            return ()
        return (
            SpatialViolation(
                self.name,
                self.subject,
                self.region,
                f"{self.predicate} predicate is false",
            ),
        )


class _RoleView(MutableMapping):
    """Live subject-keyed view over the members bound to one role.

    Reads and writes go straight through to the owning world, so mutation via
    the view and mutation via the general store cannot diverge.
    """

    __slots__ = ("_world", "_role")

    def __init__(self, world: "SpatialWorld", role: str) -> None:
        self._world = world
        self._role = role

    def _member(self, subject: str) -> str:
        return self._world.member_for_role(subject, self._role)

    def __getitem__(self, subject: str) -> Any:
        try:
            return self._world.values[(subject, self._member(subject))]
        except KeyError:
            raise KeyError(subject) from None

    def __setitem__(self, subject: str, value: Any) -> None:
        self._world.values[(subject, self._member(subject))] = value

    def __delitem__(self, subject: str) -> None:
        try:
            del self._world.values[(subject, self._member(subject))]
        except KeyError:
            raise KeyError(subject) from None

    def __iter__(self) -> Iterator[str]:
        return iter(
            [
                subject
                for subject, member in self._world.values
                if self._world.member_for_role(subject, self._role) == member
            ]
        )

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __repr__(self) -> str:
        return repr(dict(self))


@dataclass(slots=True, init=False)
class SpatialWorld:
    """Authoritative facts keyed by ``(subject, member)``.

    ``positions`` and ``states`` are accepted as constructor arguments and
    exposed as live views for the position and state roles.
    """

    zones: dict[str, Zone]
    values: dict[tuple[str, str], Any]
    roles: dict[tuple[str, str], str]
    observations: list[LocationObservation]
    derivations: DerivationSet
    #: Each member's value and instant at its previous sample, which is what a
    #: rate reads.  Written only when a member is sampled, never when a derived
    #: value is refreshed.
    history: dict[tuple[str, str], tuple[Any, datetime]]
    windows: WindowSet
    #: Crossing instants still inside their window, per counted member.
    window_entries: dict[tuple[str, str], list[datetime]]
    #: Retained samples of averaged members, held as long as they cover part of
    #: their window.
    window_samples: dict[tuple[str, str], list[tuple[datetime, float]]]
    #: The current membership bit per ``(subject, member, zone)``, kept only for
    #: zones with a deadband, where the bit depends on the previous one.  A zone
    #: without one is a pure function of the value and stores nothing.
    membership_bits: dict[tuple[str, str, str], bool]
    #: When each running total was last brought up to date.
    total_marks: dict[tuple[str, str], datetime]

    def __init__(
        self,
        regions: dict[str, Polygon] | None = None,
        positions: dict[str, Point] | None = None,
        states: dict[str, str] | None = None,
        observations: list[LocationObservation] | None = None,
        values: dict[tuple[str, str], Any] | None = None,
        roles: dict[tuple[str, str], str] | None = None,
        zones: dict[str, Zone] | None = None,
        derivations: DerivationSet | None = None,
        history: dict[tuple[str, str], tuple[Any, datetime]] | None = None,
        windows: WindowSet | None = None,
        window_entries: dict[tuple[str, str], list[datetime]] | None = None,
        window_samples: dict[tuple[str, str], list[tuple[datetime, float]]] | None = None,
        membership_bits: dict[tuple[str, str, str], bool] | None = None,
        total_marks: dict[tuple[str, str], datetime] | None = None,
    ) -> None:
        self.derivations = derivations or DerivationSet()
        self.history = dict(history or {})
        self.windows = windows or WindowSet()
        self.window_entries = {
            key: list(value) for key, value in (window_entries or {}).items()
        }
        self.window_samples = {
            key: list(value) for key, value in (window_samples or {}).items()
        }
        self.membership_bits = dict(membership_bits or {})
        self.total_marks = dict(total_marks or {})
        self.zones = dict(zones or {})
        for name, spec in (regions or {}).items():
            self.zones[name] = Zone(name, spec)
        self.values = dict(values or {})
        self.roles = dict(roles or {})
        self.observations = list(observations or [])
        for subject, value in (positions or {}).items():
            self.values[(subject, self.member_for_role(subject, POSITION_ROLE))] = value
        for subject, value in (states or {}).items():
            self.values[(subject, self.member_for_role(subject, STATE_ROLE))] = value

    def member_for_role(self, subject: str, role: str) -> str:
        """Return the member bound to ``role`` for ``subject``.

        An unbound role resolves to a member named after the role itself, which
        is what a world built directly from ``positions``/``states`` mappings
        expects.
        """

        return self.roles.get((subject, role), role)

    def bind_role(self, subject: str, role: str, member: str) -> None:
        """Bind ``role`` to a concrete member name for ``subject``."""

        self.roles[(subject, role)] = member

    def member_for_zone(self, subject: str, zone: Zone) -> str:
        """Return the member of ``subject`` that ``zone`` observes."""

        if zone.member is not None:
            return zone.member
        return self.member_for_role(subject, POSITION_ROLE)

    @property
    def regions(self) -> MutableMapping:
        return _SpecView(self, "point")

    @property
    def positions(self) -> MutableMapping:
        return _RoleView(self, POSITION_ROLE)

    @property
    def states(self) -> MutableMapping:
        return _RoleView(self, STATE_ROLE)

    def value_of(self, subject: str, member: str) -> Any:
        """Return one signal value regardless of the role it plays."""

        return self.values[(subject, member)]

    def clone(self) -> "SpatialWorld":
        return SpatialWorld(
            zones=dict(self.zones),
            values=dict(self.values),
            roles=dict(self.roles),
            observations=list(self.observations),
            derivations=self.derivations,
            history=dict(self.history),
            windows=self.windows,
            window_entries=self.window_entries,
            window_samples=self.window_samples,
            membership_bits=self.membership_bits,
            total_marks=self.total_marks,
        )

    def held_bit(self, subject: str, member: str, zone_name: str) -> bool | None:
        """The stored membership bit, or ``None`` when the zone is stateless."""

        return self.membership_bits.get((subject, member, zone_name))

    def hold_bit(
        self, subject: str, member: str, zone_name: str, held: bool
    ) -> None:
        self.membership_bits[(subject, member, zone_name)] = held

    def affects(self, member: str) -> frozenset[str]:
        """Every member a sample of ``member`` can change.

        The union of the derivation closure and the counts fed by crossings of
        this member, which together are what the frame property quantifies over.
        """

        reached = set(self.derivations.affects(member))
        for name in tuple(reached):
            reached |= self.windows.affects(name)
        return frozenset(reached)

    def commit_sample(
        self,
        subject: str,
        member: str,
        value: Any,
        observed_at: datetime | None = None,
    ) -> None:
        """Store a sampled value, then refresh everything derived from it.

        Derived members are settled before any caller reads a condition, so a
        condition never sees a value left over from the previous sample.
        """

        self.values[(subject, member)] = value
        if self.derivations:
            self.derivations.recompute(
                self.values, subject, self.history, observed_at, member
            )
        if observed_at is not None:
            self.history[(subject, member)] = (value, observed_at)

    def resettle(self, subject: str) -> None:
        """Recompute derivations after a windowed aggregate has moved.

        Window values are refreshed after the sample is committed, so anything
        derived from one would otherwise read the value it had before.
        """

        if self.derivations:
            self.derivations.recompute(self.values, subject, self.history, None, "")

    def assert_position(self, subject: str, value: Point) -> None:
        if not subject:
            raise ValueError("Position subject is required")
        self.values[(subject, self.member_for_role(subject, POSITION_ROLE))] = value

    def record_observation(self, observation: LocationObservation) -> None:
        self.observations.append(observation)

    def validate(
        self, constraints: tuple[GeofenceConstraint, ...]
    ) -> tuple[SpatialViolation, ...]:
        return tuple(
            violation
            for constraint in constraints
            for violation in constraint.evaluate(self)
        )
