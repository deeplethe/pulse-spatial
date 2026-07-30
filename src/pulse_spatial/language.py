"""Typed syntax model for the executable PULSE-S language slice."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias


@dataclass(frozen=True, slots=True)
class Reference:
    owner: str
    member: str
    #: Relations to follow from ``owner`` before reading ``member``.  Empty for
    #: every reference that predates relations, so nothing else changes shape.
    path: tuple[str, ...] = ()

    def __str__(self) -> str:
        return ".".join((self.owner, *self.path, self.member))


@dataclass(frozen=True, slots=True)
class GeometryLiteral:
    kind: str
    coordinates: tuple[tuple[float, float], ...]


ScalarValue: TypeAlias = str | int | float | bool
Value: TypeAlias = ScalarValue | GeometryLiteral


@dataclass(frozen=True, slots=True)
class Duration:
    value: float
    unit: str


@dataclass(frozen=True, slots=True)
class CrsDecl:
    name: str
    iri: str


@dataclass(frozen=True, slots=True)
class RegionDecl:
    name: str
    crs: str
    geometry: GeometryLiteral


@dataclass(frozen=True, slots=True)
class ZoneDecl:
    """A named interval over one entity member.

    ``region`` is the spatial spelling of the same idea; a zone names the
    member it observes because a non-spatial entity may carry several.
    """

    name: str
    entity: str
    member: str
    minimum: float | None = None
    maximum: float | None = None
    unit: str | None = None
    #: Set when the zone is declared over a finite state domain instead of a
    #: numeric range.
    values: tuple[str, ...] | None = None
    #: How far back inside the bounds a value must come before it counts as
    #: returned.  Zero leaves membership a pure function of the value.
    deadband: float = 0.0


@dataclass(frozen=True, slots=True)
class SignalDecl:
    """A member computed from other members of the same entity.

    Written as a call rather than with an operator: identifiers may contain
    ``-``, so ``a-b`` would tokenize as one name and quietly mean something
    else.
    """

    entity: str
    name: str
    function: str
    arguments: tuple[str, ...]
    #: Set for a windowed aggregate.  Its presence is what distinguishes one
    #: from an instantaneous derivation.
    window: "Duration | None" = None
    #: Set for a windowed count: the crossing direction and the zone crossed.
    event: str | None = None
    zone: str | None = None


@dataclass(frozen=True, slots=True)
class PropertyDecl:
    name: str
    type_name: str
    unit: str | None = None
    crs: str | None = None


@dataclass(frozen=True, slots=True)
class StateDecl:
    name: str
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EntityDecl:
    name: str
    properties: tuple[PropertyDecl, ...]
    states: tuple[StateDecl, ...]


@dataclass(frozen=True, slots=True)
class Assignment:
    member: str
    value: Value


@dataclass(frozen=True, slots=True)
class InstanceDecl:
    name: str
    entity: str
    assignments: tuple[Assignment, ...]


@dataclass(frozen=True, slots=True)
class ObservationDecl:
    reference: Reference
    #: A position or a scalar.  Evidence is a role, not a datatype, so it is not
    #: restricted to the member that happens to carry a geometry.
    value: Value
    observed_at: str
    source: str
    confidence: float | None = None
    accuracy: float | None = None
    accuracy_unit: str | None = None


@dataclass(frozen=True, slots=True)
class ConstraintDecl:
    name: str
    predicate: str
    reference: Reference
    region: str
    while_reference: Reference | None = None
    while_value: str | None = None


@dataclass(frozen=True, slots=True)
class GuardTerm:
    """One further conjunct of a process guard."""

    predicate: str
    reference: Reference
    region: str


@dataclass(frozen=True, slots=True)
class ProcessDecl:
    name: str
    parameter: str
    entity: str
    event: str
    guard_reference: Reference
    region: str
    duration: Duration | None
    transition_reference: Reference
    from_state: str
    to_state: str
    #: Conjuncts beyond the first.  The rule triggers when the conjunction of
    #: every term becomes true.
    extra_terms: tuple[GuardTerm, ...] = ()


@dataclass(frozen=True, slots=True)
class Assumption:
    reference: Reference
    value: Value


@dataclass(frozen=True, slots=True)
class SpatialQuestion:
    predicate: str
    reference: Reference
    region: str

    def __str__(self) -> str:
        return f"{self.predicate}({self.reference}, {self.region})"


@dataclass(frozen=True, slots=True)
class ValueQuestion:
    reference: Reference

    def __str__(self) -> str:
        return str(self.reference)


Question: TypeAlias = SpatialQuestion | ValueQuestion


@dataclass(frozen=True, slots=True)
class ScenarioDecl:
    name: str
    assumptions: tuple[Assumption, ...]
    run_for: Duration | None
    questions: tuple[Question, ...]


@dataclass(frozen=True, slots=True)
class ModelDocument:
    name: str
    version: str
    crs: tuple[CrsDecl, ...]
    regions: tuple[RegionDecl, ...]
    entities: tuple[EntityDecl, ...]
    instances: tuple[InstanceDecl, ...]
    observations: tuple[ObservationDecl, ...]
    constraints: tuple[ConstraintDecl, ...]
    processes: tuple[ProcessDecl, ...]
    scenarios: tuple[ScenarioDecl, ...]
    zones: tuple[ZoneDecl, ...] = ()
    signals: tuple[SignalDecl, ...] = ()
