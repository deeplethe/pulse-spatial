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


#: Registration order is the resolution order and is therefore part of the
#: observable contract: the first domain accepting a value owns it.
_REGISTRY: list[Domain] = [PointDomain()]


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


def membership(value: Any, zone: Any, predicate: str = CROSSING_PREDICATE) -> bool:
    """Return the membership bit, dispatching on the value's domain.

    This is the single indirection the temporal kernel calls.  Every event,
    monitor, and normative check in the runtime reduces to this bit.
    """

    domain = domain_for_value(value)
    if not domain.accepts_zone(zone):
        raise DomainError(
            f"zone {zone!r} does not belong to domain {domain.name!r} "
            f"selected for value {value!r}"
        )
    return domain.membership(value, zone, predicate)
