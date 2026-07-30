"""Value domains behind the uniform membership abstraction.

The temporal kernel in :mod:`pulse_spatial.runtime` never inspects geometry.
It only needs a membership bit per (value, zone) pair and the two directions in
which that bit can flip.  ``PulseFormal.Core`` already states the mechanized
semantics against an opaque ``membership : Position -> Id -> Bool``; this module
is the Python counterpart of that abstraction.

A domain owns one value type, declares which spatial-style predicates it can
answer, and computes the membership bit.  Adding a dimension means adding a
domain and registering it: the runtime, the monitor lifecycle, and the ordering
contract stay untouched, and the Lean safety theorems continue to apply because
they quantify over the membership bit rather than over any particular geometry.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Protocol, runtime_checkable

from .geometry import Point, Polygon, covered_by, within


#: Strict containment; excludes the zone boundary.
PREDICATE_INSIDE = "inside"
#: Containment including the zone boundary.
PREDICATE_COVERED_BY = "coveredBy"

#: The predicate used to derive ``enters``/``leaves`` crossings.  Boundary
#: contact counts as membership so that a sample landing exactly on the border
#: does not produce a spurious pair of opposite events.
CROSSING_PREDICATE = PREDICATE_COVERED_BY


class DomainError(ValueError):
    """Raised when a value, zone, or predicate does not fit any domain."""


@runtime_checkable
class Domain(Protocol):
    """One value type plus the membership predicates it can answer."""

    name: str

    def accepts_value(self, value: Any) -> bool:
        """Return whether this domain owns ``value``."""

    def accepts_zone(self, zone: Any) -> bool:
        """Return whether ``zone`` is a well-formed zone for this domain."""

    def supported_predicates(self) -> frozenset[str]:
        """Return the predicate names this domain can answer."""

    def membership(self, value: Any, zone: Any, predicate: str) -> bool:
        """Return the membership bit for ``value`` in ``zone``."""

    def zone_applies(self, value: Any, zone: Any) -> bool:
        """Return whether ``zone`` can be evaluated against ``value`` at all.

        A zone that does not apply is skipped silently rather than raising, so
        that a model may declare zones over frames a given subject never uses.
        """

    def require_compatible_update(
        self, subject: str, source: Any, target: Any
    ) -> None:
        """Raise if replacing ``source`` with ``target`` is not admissible."""


class PointDomain:
    """Point-in-Polygon membership for the executable spatial slice.

    Both predicates are planar over the declared CRS, matching the reference
    engines the artifact compares against.  Planar agreement is not geodesic
    correctness; see ``docs/standards-map.md`` for the boundary.
    """

    name = "point"

    _PREDICATES = {
        PREDICATE_INSIDE: within,
        PREDICATE_COVERED_BY: covered_by,
    }

    def accepts_value(self, value: Any) -> bool:
        return isinstance(value, Point)

    def accepts_zone(self, zone: Any) -> bool:
        return isinstance(zone, Polygon)

    def supported_predicates(self) -> frozenset[str]:
        return frozenset(self._PREDICATES)

    def membership(self, value: Any, zone: Any, predicate: str) -> bool:
        test = self._PREDICATES.get(predicate)
        if test is None:
            raise DomainError(
                f"domain {self.name!r} does not support predicate {predicate!r}"
            )
        if not self.accepts_value(value):
            raise DomainError(f"domain {self.name!r} cannot evaluate {value!r}")
        if not self.accepts_zone(zone):
            raise DomainError(f"domain {self.name!r} cannot use zone {zone!r}")
        return bool(test(value, zone))

    def zone_applies(self, value: Any, zone: Any) -> bool:
        # A polygon declared in another CRS is not comparable, and skipping it
        # preserves the pre-existing per-region CRS filter in the runtime.
        return isinstance(zone, Polygon) and zone.crs == value.crs

    def require_compatible_update(
        self, subject: str, source: Any, target: Any
    ) -> None:
        if source.crs != target.crs:
            raise ValueError(
                f"Cannot move {subject!r} between CRSs: "
                f"{source.crs!r} != {target.crs!r}"
            )


@dataclass(frozen=True, slots=True)
class Interval:
    """A closed numeric range with an optional declared unit.

    The two predicates mirror the spatial pair exactly: the endpoints are the
    boundary, so ``coveredBy`` admits them and ``inside`` excludes them.  That
    correspondence is why the same event vocabulary applies unchanged.
    """

    minimum: float
    maximum: float
    unit: str | None = None
    #: How far back inside the bounds a value must come before it counts as
    #: having returned.  Leaving uses the plain bounds; re-entering uses bounds
    #: tightened by this much, so a value oscillating within it crosses once
    #: rather than on every sample.
    deadband: float = 0.0

    def __post_init__(self) -> None:
        if not isfinite(self.minimum) or not isfinite(self.maximum):
            raise ValueError("Interval bounds must be finite")
        if self.minimum > self.maximum:
            raise ValueError("Interval lower bound cannot exceed its upper bound")
        if not isfinite(self.deadband) or self.deadband < 0:
            raise ValueError("Interval deadband must be finite and non-negative")
        if 2 * self.deadband > self.maximum - self.minimum:
            raise ValueError("Interval deadband cannot exceed half its width")

    @property
    def stateful(self) -> bool:
        return self.deadband > 0.0

    def re_entry(self) -> "Interval":
        """The tightened interval a value must reach to count as returned."""

        return Interval(
            self.minimum + self.deadband, self.maximum - self.deadband, self.unit
        )

    def on_boundary(self, value: float) -> bool:
        return value == self.minimum or value == self.maximum


class NumericDomain:
    """Scalar membership in a declared interval.

    Values carry no unit at runtime; the compiler is responsible for rejecting
    a zone whose declared unit differs from the member it observes, exactly as
    the spatial path rejects a CRS mismatch.
    """

    name = "numeric"

    def accepts_value(self, value: Any) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def accepts_zone(self, zone: Any) -> bool:
        return isinstance(zone, Interval)

    def supported_predicates(self) -> frozenset[str]:
        return frozenset({PREDICATE_INSIDE, PREDICATE_COVERED_BY})

    def membership(self, value: Any, zone: Any, predicate: str) -> bool:
        if predicate not in self.supported_predicates():
            raise DomainError(
                f"domain {self.name!r} does not support predicate {predicate!r}"
            )
        if not self.accepts_value(value):
            raise DomainError(f"domain {self.name!r} cannot evaluate {value!r}")
        if not self.accepts_zone(zone):
            raise DomainError(f"domain {self.name!r} cannot use zone {zone!r}")
        if predicate == PREDICATE_INSIDE:
            return zone.minimum < value < zone.maximum
        return zone.minimum <= value <= zone.maximum

    def zone_applies(self, value: Any, zone: Any) -> bool:
        return isinstance(zone, Interval)

    def require_compatible_update(
        self, subject: str, source: Any, target: Any
    ) -> None:
        return None


@dataclass(frozen=True, slots=True)
class ValueSet:
    """A set of admissible values drawn from a finite state domain."""

    values: frozenset[str]

    def __post_init__(self) -> None:
        if not self.values:
            raise ValueError("A value set requires at least one value")


class EnumDomain:
    """Membership in a set of categorical values.

    A finite value domain has no boundary, so ``inside`` and ``coveredBy``
    coincide here.  That is why :meth:`supported_predicates` is part of the
    protocol: predicate availability is a property of the domain, and the
    compiler is expected to consult it rather than assume the spatial pair.
    """

    name = "enum"

    def accepts_value(self, value: Any) -> bool:
        return isinstance(value, str)

    def accepts_zone(self, zone: Any) -> bool:
        return isinstance(zone, ValueSet)

    def supported_predicates(self) -> frozenset[str]:
        return frozenset({PREDICATE_INSIDE, PREDICATE_COVERED_BY})

    def membership(self, value: Any, zone: Any, predicate: str) -> bool:
        if predicate not in self.supported_predicates():
            raise DomainError(
                f"domain {self.name!r} does not support predicate {predicate!r}"
            )
        if not self.accepts_value(value):
            raise DomainError(f"domain {self.name!r} cannot evaluate {value!r}")
        if not self.accepts_zone(zone):
            raise DomainError(f"domain {self.name!r} cannot use zone {zone!r}")
        return value in zone.values

    def zone_applies(self, value: Any, zone: Any) -> bool:
        return isinstance(zone, ValueSet)

    def require_compatible_update(
        self, subject: str, source: Any, target: Any
    ) -> None:
        return None


#: Registration order is the resolution order and is therefore part of the
#: observable contract: the first domain accepting a value owns it.
_REGISTRY: list[Domain] = [PointDomain(), NumericDomain(), EnumDomain()]


def register_domain(domain: Domain) -> None:
    """Append ``domain`` to the resolution order."""

    if any(existing.name == domain.name for existing in _REGISTRY):
        raise DomainError(f"domain {domain.name!r} is already registered")
    _REGISTRY.append(domain)


def registered_domains() -> tuple[Domain, ...]:
    return tuple(_REGISTRY)


def domain_for_value(value: Any) -> Domain:
    for domain in _REGISTRY:
        if domain.accepts_value(value):
            return domain
    raise DomainError(f"no registered domain accepts value {value!r}")


def domain_for_zone(zone: Any) -> Domain:
    for domain in _REGISTRY:
        if domain.accepts_zone(zone):
            return domain
    raise DomainError(f"no registered domain accepts zone {zone!r}")


def membership(
    value: Any,
    zone: Any,
    predicate: str = CROSSING_PREDICATE,
    previous: bool | None = None,
) -> bool:
    """Return the membership bit, dispatching on the value's domain.

    This is the single indirection the temporal kernel calls.  Every event,
    monitor, and normative check in the runtime reduces to this bit.

    ``previous`` is the bit this value is replacing.  It matters only for a zone
    with a deadband, where leaving uses the plain bounds and re-entering uses
    tightened ones, so the bit depends on where the value came from and not only
    on where it is.  Without a deadband it is ignored and the bit stays a pure
    function of the value.
    """

    domain = domain_for_value(value)
    if not domain.accepts_zone(zone):
        raise DomainError(
            f"zone {zone!r} does not belong to domain {domain.name!r} "
            f"selected for value {value!r}"
        )
    if previous is False and isinstance(zone, Interval) and zone.stateful:
        # Outside already: the value has to reach the tightened interval before
        # it counts as returned.
        return domain.membership(value, zone.re_entry(), predicate)
    return domain.membership(value, zone, predicate)
