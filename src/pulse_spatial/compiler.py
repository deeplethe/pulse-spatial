"""Semantic validation and compilation from PULSE-S syntax to the runtime."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, TypeVar

from .conditions import Atom, Condition
from .derived import (
    Derivation,
    DerivationError,
    DerivationSet,
    difference,
    rate_of_change,
    ratio,
)
from .domains import (
    PREDICATE_COVERED_BY,
    PREDICATE_INSIDE,
    Interval,
    ValueSet,
    membership,
)
from .geometry import Point, Polygon, covered_by, within
from .language import (
    Duration,
    EntityDecl,
    GeometryLiteral,
    ModelDocument,
    Question,
    Reference,
    ScenarioDecl,
    SpatialQuestion,
    ValueQuestion,
)
from .model import (
    POSITION_ROLE,
    STATE_ROLE,
    GeofenceConstraint,
    Link,
    Zone,
    LocationObservation,
    SpatialViolation,
    SpatialWorld,
)
from .parser import parse_pulse
from .windows import (
    WindowedAverage,
    WindowedCount,
    WindowedExtreme,
    WindowError,
    WindowSet,
    RunningTotal,
)
from .runtime import (
    EventKind,
    GeofenceRule,
    ScenarioResult,
    SpatialRuntime,
    TemporalSpatialRuntime,
)


class PulseModelError(ValueError):
    """Raised when a parsed PULSE-S document is not semantically valid."""


#: Member types a numeric zone may observe.
_NUMERIC_TYPES = frozenset({"Integer", "Decimal"})

#: Signal functions and their arity.  Deliberately only the two the collected
#: rules needed: a difference expresses both a comparison between live signals
#: and a margin to a moving bound, and a rate expresses a drilling break.
_SIGNAL_FUNCTIONS = {"difference": 2, "rate": 1, "ratio": 2}

#: Windowed aggregates, distinguished by taking an `over` window.  A count
#: expresses a chattering alarm or a starts-per-hour rating; an average
#: expresses an exposure limit.
_WINDOW_FUNCTIONS = frozenset({"count", "average", "max", "min", "total"})


@dataclass(frozen=True, slots=True)
class CompiledScenario:
    declaration: ScenarioDecl
    #: Point assumptions only, preserved as the canonical-IR surface that the
    #: Lean exporter is compared against.
    moves: tuple[tuple[str, Point], ...]
    #: Every assumption as ``(subject, member, value)`` in declaration order.
    #: This is what the runtime applies, so a mixed-domain scenario keeps the
    #: declared ordering that a split by domain would lose.
    actions: tuple[tuple[str, str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class QuestionAnswer:
    question: str
    value: object


@dataclass(frozen=True, slots=True)
class ScenarioReport:
    name: str
    started_at: datetime
    completed_at: datetime
    horizon_seconds: float | None
    result: ScenarioResult
    answers: tuple[QuestionAnswer, ...]


@dataclass(slots=True)
class CompiledModel:
    document: ModelDocument
    world: SpatialWorld
    rules: tuple[GeofenceRule, ...]
    constraints: tuple[GeofenceConstraint, ...]
    scenarios: dict[str, CompiledScenario]
    instance_entities: dict[str, str]
    spatial_members: dict[str, str]
    state_members: dict[str, str]
    instance_values: dict[tuple[str, str], object]

    def runtime(self) -> SpatialRuntime:
        return SpatialRuntime(self.world, self.rules, self.instance_entities)

    def temporal_runtime(self, initial_time: datetime) -> TemporalSpatialRuntime:
        return TemporalSpatialRuntime(
            self.world,
            initial_time,
            self.rules,
            declared_subjects=self.instance_entities,
        )

    def validate(self) -> tuple[SpatialViolation, ...]:
        return self.world.validate(self.constraints)

    def run_scenario(
        self,
        name: str,
        initial_time: datetime | None = None,
        source_runtime: TemporalSpatialRuntime | None = None,
    ) -> ScenarioReport:
        """Execute a scenario on an isolated temporal branch.

        When ``source_runtime`` is supplied, its asserted state, evidence,
        object states, clock, and pending monitors are cloned.  Otherwise the
        compiled base world is cloned with an empty monitor set.  Untimed
        assumptions are applied in declaration order after advancing the branch
        to the later of its clock, latest observation, and ``initial_time``.
        ``run N`` then advances by exactly ``N`` seconds before questions are
        answered.  The source runtime and compiled world are never mutated.
        """

        try:
            scenario = self.scenarios[name]
        except KeyError as error:
            raise PulseModelError(f"unknown scenario {name!r}") from error

        source_world = self.world if source_runtime is None else source_runtime.world
        latest_observation = max(
            (observation.observed_at for observation in source_world.observations),
            default=datetime(1970, 1, 1, tzinfo=timezone.utc),
        )
        if initial_time is not None and initial_time.utcoffset() is None:
            raise PulseModelError("scenario start time must include a UTC offset")

        if source_runtime is None:
            branch_clock = latest_observation
            runtime = TemporalSpatialRuntime(
                self.world.clone(),
                branch_clock,
                self.rules,
                declared_subjects=self.instance_entities,
            )
        else:
            if source_runtime.rules != self.rules:
                raise PulseModelError("scenario source runtime uses different rules")
            if source_runtime.world.regions != self.world.regions:
                raise PulseModelError("scenario source runtime uses different regions")
            if source_runtime.declared_subjects != frozenset(self.instance_entities):
                raise PulseModelError(
                    "scenario source runtime uses different declared subjects"
                )
            runtime = source_runtime.clone()
            branch_clock = runtime.current_time

        initial_time = max(
            branch_clock,
            latest_observation,
            initial_time or branch_clock,
        )

        horizon_seconds = _duration_seconds(scenario.declaration.run_for)
        events = list(runtime.advance_to(initial_time))
        for subject, member, target in scenario.actions:
            step = runtime.update_at(subject, member, target, initial_time)
            events.extend(step.sustained)
            events.extend(step.instantaneous)

        completed_at = initial_time
        if horizon_seconds is not None:
            completed_at = initial_time + timedelta(seconds=horizon_seconds)
            events.extend(runtime.advance_to(completed_at))

        result = ScenarioResult(runtime.world, tuple(events))
        answers = tuple(
            QuestionAnswer(str(question), self._answer(question, result.world))
            for question in scenario.declaration.questions
        )
        return ScenarioReport(
            name,
            initial_time,
            completed_at,
            horizon_seconds,
            result,
            answers,
        )

    def _answer(self, question: Question, world: SpatialWorld) -> object:
        if isinstance(question, SpatialQuestion):
            reference = question.reference
            zone = world.zones[question.region]
            member = (
                zone.member
                if zone.member is not None
                else world.member_for_role(reference.owner, POSITION_ROLE)
            )
            return membership(
                world.values[(reference.owner, member)], zone.spec, question.predicate
            )

        reference = question.reference
        entity = self.instance_entities[reference.owner]
        if self.spatial_members.get(entity) == reference.member:
            return world.positions[reference.owner]
        if self.state_members.get(entity) == reference.member:
            return world.states[reference.owner]
        key = (reference.owner, reference.member)
        if key in world.values:
            return world.values[key]
        return self.instance_values[key]


_Named = TypeVar("_Named")


def _index_unique(items: Iterable[_Named], label: str) -> dict[str, _Named]:
    result: dict[str, _Named] = {}
    for item in items:
        name = getattr(item, "name")
        if name in result:
            raise PulseModelError(f"duplicate {label} {name!r}")
        result[name] = item
    return result


def _duration_seconds(duration: Duration | None) -> float | None:
    if duration is None:
        return None
    factors = {"ms": 0.001, "s": 1.0, "min": 60.0, "h": 3600.0, "day": 86400.0}
    return duration.value * factors[duration.unit]


def _point(literal: GeometryLiteral, crs: str, context: str) -> Point:
    if literal.kind != "Point":
        raise PulseModelError(f"{context} requires a Point value")
    x, y = literal.coordinates[0]
    try:
        return Point(x, y, crs)
    except ValueError as error:
        raise PulseModelError(f"invalid geometry for {context}: {error}") from error


def _polygon(literal: GeometryLiteral, crs: str, context: str) -> Polygon:
    if literal.kind != "Polygon":
        raise PulseModelError(f"{context} requires a Polygon value")
    try:
        return Polygon.from_xy(literal.coordinates, crs)
    except ValueError as error:
        raise PulseModelError(f"invalid geometry for {context}: {error}") from error


def _entity_members(entity: EntityDecl) -> dict[str, object]:
    members: dict[str, object] = {}
    for member in (*entity.properties, *entity.states):
        if member.name in members:
            raise PulseModelError(
                f"duplicate member {member.name!r} in entity {entity.name!r}"
            )
        members[member.name] = member
    return members


def _validate_scalar(value: object, type_name: str, context: str) -> None:
    valid = {
        "String": isinstance(value, str),
        "Integer": isinstance(value, int) and not isinstance(value, bool),
        "Decimal": isinstance(value, (int, float)) and not isinstance(value, bool),
        "Boolean": isinstance(value, bool),
    }
    if type_name not in valid:
        raise PulseModelError(
            f"{context} uses unsupported scalar type {type_name!r}"
        )
    if not valid[type_name]:
        raise PulseModelError(f"{context} must have type {type_name}")


def _require_instance_reference(
    reference: Reference,
    instances: dict[str, object],
    instance_entities: dict[str, str],
    entity_members: dict[str, dict[str, object]],
) -> str:
    if reference.owner not in instances:
        raise PulseModelError(f"unknown instance {reference.owner!r} in {reference}")
    entity_name = instance_entities[reference.owner]
    if reference.member not in entity_members[entity_name]:
        raise PulseModelError(
            f"unknown member {reference.member!r} on instance {reference.owner!r}"
        )
    return entity_name


def compile_document(document: ModelDocument) -> CompiledModel:
    """Resolve and validate a parsed document, producing an executable model."""

    crs_declarations = _index_unique(document.crs, "CRS")
    if not crs_declarations:
        raise PulseModelError("the model must declare at least one CRS")
    for declaration in crs_declarations.values():
        if not declaration.iri:
            raise PulseModelError(f"CRS {declaration.name!r} has an empty IRI")

    region_declarations = _index_unique(document.regions, "region")
    regions: dict[str, Polygon] = {}
    for name, declaration in region_declarations.items():
        if declaration.crs not in crs_declarations:
            raise PulseModelError(
                f"region {name!r} references unknown CRS {declaration.crs!r}"
            )
        regions[name] = _polygon(
            declaration.geometry,
            crs_declarations[declaration.crs].iri,
            f"region {name!r}",
        )

    entities = _index_unique(document.entities, "entity")
    entity_members = {name: _entity_members(entity) for name, entity in entities.items()}
    #: (entity, member) -> the entity a relation points at.
    relation_targets: dict[tuple[str, str], str] = {}
    zone_declarations = _index_unique(document.zones, "zone")
    for name in zone_declarations:
        if name in region_declarations:
            raise PulseModelError(f"zone {name!r} collides with a region of that name")
    spatial_members: dict[str, str] = {}
    state_members: dict[str, str] = {}
    #: Every state member of each entity, not only the one holding the role.
    all_state_members: dict[str, dict[str, object]] = {}
    for entity_name, entity in entities.items():
        for member in entity.properties:
            if member.type_name != "Point" and member.crs is not None:
                raise PulseModelError(
                    f"non-spatial property {entity_name}.{member.name} cannot declare a CRS"
                )
            if member.type_name == "Point" and member.unit is not None:
                raise PulseModelError(
                    f"spatial property {entity_name}.{member.name} cannot declare a unit"
                )
        spatial = [member for member in entity.properties if member.type_name == "Point"]
        unsupported_geometry = [
            member
            for member in entity.properties
            if member.type_name in {"LineString", "Polygon", "Trajectory"}
        ]
        if unsupported_geometry:
            names = ", ".join(member.name for member in unsupported_geometry)
            raise PulseModelError(
                f"entity {entity_name!r} uses geometry not executable in this slice: {names}"
            )
        if len(spatial) > 1:
            raise PulseModelError(
                f"entity {entity_name!r} may have at most one Point property in this slice"
            )
        # A member typed by another entity is a relation, projected as an OWL
        # object property.  It carries no unit and no CRS.
        for member in entity.properties:
            if member.type_name not in entities:
                continue
            if member.unit is not None or member.crs is not None:
                raise PulseModelError(
                    f"relation {entity_name}.{member.name} cannot declare a unit or CRS"
                )
            relation_targets[(entity_name, member.name)] = member.type_name
        if spatial:
            member = spatial[0]
            if member.crs is None:
                raise PulseModelError(
                    f"spatial property {entity_name}.{member.name} requires a CRS"
                )
            if member.crs not in crs_declarations:
                raise PulseModelError(
                    f"spatial property {entity_name}.{member.name} references unknown CRS "
                    f"{member.crs!r}"
                )
            spatial_members[entity_name] = member.name
        for state in entity.states:
            if len(set(state.values)) != len(state.values):
                raise PulseModelError(
                    f"state domain {entity_name}.{state.name} contains duplicates"
                )
        if entity.states:
            # The first declared state carries the state role, which is what
            # `world.states` and the projection read.  Rules name the member
            # they write, so further states are ordinary members.
            state_members[entity_name] = entity.states[0].name
            all_state_members[entity_name] = {
                state.name: state for state in entity.states
            }

    # Signals resolve before zones, because a zone may observe a derived member.
    derived_names: dict[str, str] = {}
    derivations: list[Derivation] = []
    windowed_averages: list[WindowedAverage] = []
    windowed_extremes: list[WindowedExtreme] = []
    running_totals: list[RunningTotal] = []
    #: Counts wait for the zone declarations, which are resolved after signals.
    pending_counts: list[tuple[str, str, str | None, bool, float, str]] = []
    for declaration in document.signals:
        entity = entities.get(declaration.entity)
        if entity is None:
            raise PulseModelError(
                f"signal {declaration.name!r} references unknown entity "
                f"{declaration.entity!r}"
            )
        if declaration.name in entity_members[declaration.entity]:
            raise PulseModelError(
                f"signal {declaration.name!r} collides with a declared member of "
                f"{declaration.entity!r}"
            )
        if declaration.name in derived_names:
            # One derivation set serves the whole model, so names are global.
            raise PulseModelError(f"duplicate signal name {declaration.name!r}")
        if declaration.function in _WINDOW_FUNCTIONS:
            if declaration.function != "total" and declaration.window is None:
                raise PulseModelError(
                    f"signal {declaration.name!r} needs an `over` window"
                )
            if declaration.function == "total" and declaration.window is not None:
                # A total accumulates from the first sample and never forgets,
                # so a window would be meaningless rather than merely unused.
                raise PulseModelError(
                    f"signal {declaration.name!r} accumulates without a window"
                )
            seconds = _duration_seconds(declaration.window) or 0.0
            source = declaration.arguments[0]
            if declaration.function in {"average", "max", "min", "total"}:
                member = next(
                    (item for item in entity.properties if item.name == source), None
                )
                numeric_signal = derived_names.get(source) == declaration.entity
                if member is None and not numeric_signal:
                    raise PulseModelError(
                        f"signal {declaration.name!r} reads unknown member "
                        f"{declaration.entity}.{source}"
                    )
                if member is not None and member.type_name not in _NUMERIC_TYPES:
                    raise PulseModelError(
                        f"signal {declaration.name!r} reads "
                        f"{declaration.entity}.{source}, which is "
                        f"{member.type_name} rather than numeric"
                    )
                if declaration.function == "average":
                    windowed_averages.append(
                        WindowedAverage(declaration.name, source, seconds)
                    )
                elif declaration.function == "total":
                    running_totals.append(RunningTotal(declaration.name, source))
                else:
                    windowed_extremes.append(
                        WindowedExtreme(
                            declaration.name,
                            source,
                            seconds,
                            declaration.function == "max",
                        )
                    )
            else:
                if declaration.event not in {"enters", "leaves"}:
                    raise PulseModelError(
                        f"signal {declaration.name!r} counts {declaration.event!r}; "
                        f"only enters and leaves are crossings"
                    )
                pending_counts.append(
                    (
                        declaration.name,
                        source,
                        declaration.zone,
                        declaration.event == "enters",
                        seconds,
                        declaration.entity,
                    )
                )
            derived_names[declaration.name] = declaration.entity
            continue
        arity = _SIGNAL_FUNCTIONS.get(declaration.function)
        if arity is None:
            known = ", ".join(sorted(_SIGNAL_FUNCTIONS))
            raise PulseModelError(
                f"signal {declaration.name!r} uses unknown function "
                f"{declaration.function!r}; known functions are {known}"
            )
        if len(declaration.arguments) != arity:
            raise PulseModelError(
                f"signal {declaration.name!r} takes {arity} argument(s), "
                f"got {len(declaration.arguments)}"
            )
        for argument in declaration.arguments:
            source = next(
                (item for item in entity.properties if item.name == argument), None
            )
            if source is not None:
                if source.type_name not in _NUMERIC_TYPES:
                    raise PulseModelError(
                        f"signal {declaration.name!r} reads "
                        f"{declaration.entity}.{argument}, which is "
                        f"{source.type_name} rather than numeric"
                    )
                continue
            if derived_names.get(argument) == declaration.entity:
                continue
            raise PulseModelError(
                f"signal {declaration.name!r} reads unknown member "
                f"{declaration.entity}.{argument}"
            )
        derived_names[declaration.name] = declaration.entity
        if declaration.function == "difference":
            derivations.append(
                difference(declaration.name, *declaration.arguments)
            )
        elif declaration.function == "ratio":
            derivations.append(ratio(declaration.name, *declaration.arguments))
        else:
            derivations.append(
                rate_of_change(declaration.name, declaration.arguments[0])
            )
    try:
        derivation_set = DerivationSet(derivations)
    except DerivationError as error:
        raise PulseModelError(f"invalid signal declarations: {error}") from error

    # A derived member can be read by a constraint or a question, but never
    # assigned: an instance does not supply it and a scenario may not assume it,
    # since its value follows from its inputs.
    readable_members = {
        name: dict(members) for name, members in entity_members.items()
    }
    for signal_name, owner in derived_names.items():
        readable_members[owner][signal_name] = "signal"

    # Numeric zones bind to a declared member, so unlike a region they are
    # scoped to one entity and only apply to that entity's instances.
    numeric_zones: dict[str, Zone] = {}
    zone_entities: dict[str, str] = {}
    for name, declaration in zone_declarations.items():
        entity = entities.get(declaration.entity)
        if entity is None:
            raise PulseModelError(
                f"zone {name!r} references unknown entity {declaration.entity!r}"
            )
        if declaration.values is not None:
            state = next(
                (item for item in entity.states if item.name == declaration.member),
                None,
            )
            if state is None:
                raise PulseModelError(
                    f"zone {name!r} declares a value set, so "
                    f"{declaration.entity}.{declaration.member} must be a state member"
                )
            unknown = [
                value for value in declaration.values if value not in state.values
            ]
            if unknown:
                raise PulseModelError(
                    f"zone {name!r} uses values outside "
                    f"{declaration.entity}.{declaration.member}: {', '.join(unknown)}"
                )
            numeric_zones[name] = Zone(
                name, ValueSet(frozenset(declaration.values)), member=declaration.member
            )
            zone_entities[name] = declaration.entity
            continue
        if derived_names.get(declaration.member) == declaration.entity:
            # A derived member is numeric by construction and carries no unit,
            # so a zone over one may not claim a unit either.
            if declaration.unit is not None:
                raise PulseModelError(
                    f"zone {name!r} declares a unit, but "
                    f"{declaration.entity}.{declaration.member} is a signal and "
                    f"carries none"
                )
            try:
                interval = Interval(
                    declaration.minimum,
                    declaration.maximum,
                    deadband=declaration.deadband,
                )
            except ValueError as error:
                raise PulseModelError(
                    f"zone {name!r} is not a valid interval: {error}"
                ) from error
            numeric_zones[name] = Zone(name, interval, member=declaration.member)
            zone_entities[name] = declaration.entity
            continue
        member = next(
            (item for item in entity.properties if item.name == declaration.member),
            None,
        )
        if member is None:
            raise PulseModelError(
                f"zone {name!r} references unknown member "
                f"{declaration.entity}.{declaration.member}"
            )
        if member.type_name not in _NUMERIC_TYPES:
            raise PulseModelError(
                f"zone {name!r} requires a numeric member, but "
                f"{declaration.entity}.{declaration.member} is {member.type_name}"
            )
        if declaration.unit is not None and member.unit != declaration.unit:
            raise PulseModelError(
                f"zone {name!r} declares unit {declaration.unit!r} but "
                f"{declaration.entity}.{declaration.member} declares {member.unit!r}"
            )
        try:
            interval = Interval(
                declaration.minimum,
                declaration.maximum,
                member.unit,
                declaration.deadband,
            )
        except ValueError as error:
            raise PulseModelError(f"zone {name!r} is not a valid interval: {error}") from error
        numeric_zones[name] = Zone(name, interval, member=declaration.member)
        zone_entities[name] = declaration.entity

    # Counts resolve after zones, since a count names the zone it crosses.
    windowed_counts: list[WindowedCount] = []
    for name, source, zone_name, entering, seconds, owner in pending_counts:
        if zone_name in numeric_zones:
            zone = numeric_zones[zone_name]
            if zone_entities[zone_name] != owner:
                raise PulseModelError(
                    f"signal {name!r} counts crossings of zone {zone_name!r}, "
                    f"declared over {zone_entities[zone_name]!r}, not {owner!r}"
                )
            if zone.member != source:
                raise PulseModelError(
                    f"signal {name!r} counts crossings of {source!r} but zone "
                    f"{zone_name!r} observes {zone.member!r}"
                )
        elif zone_name in regions:
            if spatial_members.get(owner) != source:
                raise PulseModelError(
                    f"signal {name!r} counts crossings of region {zone_name!r} "
                    f"against {source!r}, which is not the Point property"
                )
        else:
            raise PulseModelError(
                f"signal {name!r} counts crossings of unknown zone {zone_name!r}"
            )
        windowed_counts.append(
            WindowedCount(name, source, zone_name, entering, seconds)
        )
    try:
        window_set = WindowSet(
            windowed_counts, windowed_averages, windowed_extremes, running_totals
        )
    except WindowError as error:
        raise PulseModelError(f"invalid windowed signals: {error}") from error

    instances = _index_unique(document.instances, "instance")
    instance_entities: dict[str, str] = {}
    instance_values: dict[tuple[str, str], object] = {}
    scalar_values: dict[tuple[str, str], object] = {}
    pending_links: list[tuple[str, str, str, str]] = []
    positions: dict[str, Point] = {}
    states: dict[str, str] = {}
    for instance_name, instance in instances.items():
        if instance.entity not in entities:
            raise PulseModelError(
                f"instance {instance_name!r} has unknown entity {instance.entity!r}"
            )
        instance_entities[instance_name] = instance.entity
        members = entity_members[instance.entity]
        assignments: dict[str, object] = {}
        for assignment in instance.assignments:
            if assignment.member in assignments:
                raise PulseModelError(
                    f"duplicate assignment {instance_name}.{assignment.member}"
                )
            if assignment.member not in members:
                raise PulseModelError(
                    f"unknown member {instance_name}.{assignment.member}"
                )
            assignments[assignment.member] = assignment.value
        missing = set(members) - set(assignments)
        if missing:
            raise PulseModelError(
                f"instance {instance_name!r} is missing assignments: "
                f"{', '.join(sorted(missing))}"
            )

        entity = entities[instance.entity]
        for member in entity.properties:
            value = assignments[member.name]
            if member.type_name == "Point":
                assert member.crs is not None
                if not isinstance(value, GeometryLiteral):
                    raise PulseModelError(
                        f"{instance_name}.{member.name} requires a Point value"
                    )
                compiled_value = _point(
                    value,
                    crs_declarations[member.crs].iri,
                    f"{instance_name}.{member.name}",
                )
                positions[instance_name] = compiled_value
                instance_values[(instance_name, member.name)] = compiled_value
            elif (instance.entity, member.name) in relation_targets:
                if not isinstance(value, str):
                    raise PulseModelError(
                        f"{instance_name}.{member.name} must name an instance of "
                        f"{member.type_name!r}"
                    )
                # Targets are resolved after every instance is known, so a
                # relation may point forwards as well as backwards.
                pending_links.append((instance_name, member.name, value, member.type_name))
                link = Link(value)
                instance_values[(instance_name, member.name)] = link
                # Relations are authoritative facts, so they belong in the world
                # and in the projected graph alongside the other members.
                scalar_values[(instance_name, member.name)] = link
                continue
            else:
                if isinstance(value, GeometryLiteral):
                    raise PulseModelError(
                        f"{instance_name}.{member.name} does not accept geometry"
                    )
                _validate_scalar(
                    value, member.type_name, f"{instance_name}.{member.name}"
                )
                instance_values[(instance_name, member.name)] = value
                # Scalars are authoritative facts too: a zone over this member
                # can only detect a crossing if the runtime holds its value.
                scalar_values[(instance_name, member.name)] = value
        for state in entity.states:
            value = assignments[state.name]
            if not isinstance(value, str) or value not in state.values:
                raise PulseModelError(
                    f"{instance_name}.{state.name} must be one of {state.values!r}"
                )
            # Only the role-carrying state goes through the subject-keyed map;
            # the rest are ordinary members, or the last declared would
            # overwrite the first in the role's slot.
            if state.name == state_members.get(instance.entity):
                states[instance_name] = value
            instance_values[(instance_name, state.name)] = value
            scalar_values[(instance_name, state.name)] = value

    for owner, member_name, target, expected in pending_links:
        if target not in instances:
            raise PulseModelError(
                f"{owner}.{member_name} names unknown instance {target!r}"
            )
        actual = instance_entities[target]
        if actual != expected:
            raise PulseModelError(
                f"{owner}.{member_name} requires an instance of {expected!r}, but "
                f"{target!r} is a {actual!r}"
            )

    # Bind each instance's declared member names to the position and state
    # roles, so the role views resolve to the model's own vocabulary rather
    # than to a hard-coded member name.
    roles: dict[tuple[str, str], str] = {}
    for instance_name, entity_name in instance_entities.items():
        spatial_member = spatial_members.get(entity_name)
        if spatial_member is not None:
            roles[(instance_name, POSITION_ROLE)] = spatial_member
        state_member = state_members.get(entity_name)
        if state_member is not None:
            roles[(instance_name, STATE_ROLE)] = state_member

    world = SpatialWorld(
        regions=regions,
        positions=positions,
        states=states,
        roles=roles,
        zones=dict(numeric_zones),
        values=dict(scalar_values),
        derivations=derivation_set,
        windows=window_set,
    )
    # Settle derived members once, so a model is queryable before any sample.
    for instance_name in instances:
        derivation_set.recompute(world.values, instance_name)
    # A count of nothing is zero, not absent, so a zone over one reads
    # correctly before any crossing has happened.
    world.values.update(window_set.initial_values(instances))
    for observation in document.observations:
        # Checked before resolution, so a signal is named as such rather than
        # reported as an unknown member.
        if derived_names.get(observation.reference.member) is not None:
            raise PulseModelError(
                f"observation target {observation.reference} is a signal: observe "
                f"its inputs instead"
            )
        entity_name = _require_instance_reference(
            observation.reference, instances, instance_entities, entity_members
        )
        member = next(
            (
                item
                for item in entities[entity_name].properties
                if item.name == observation.reference.member
            ),
            None,
        )
        if member is None:
            raise PulseModelError(
                f"observation target {observation.reference} is not a property"
            )
        if (entity_name, member.name) in relation_targets:
            raise PulseModelError(
                f"observation target {observation.reference} is a relation, which "
                f"carries no evidence"
            )
        try:
            observed_at = datetime.fromisoformat(observation.observed_at)
        except ValueError as error:
            raise PulseModelError(
                f"invalid observation time {observation.observed_at!r}"
            ) from error
        accuracy_m = observation.accuracy
        if accuracy_m is not None and observation.accuracy_unit == "km":
            accuracy_m *= 1000
        is_spatial = spatial_members.get(entity_name) == observation.reference.member
        if is_spatial:
            if not isinstance(observation.value, GeometryLiteral):
                raise PulseModelError(
                    f"observation {observation.reference} requires a Point"
                )
            assert member.crs is not None
            observed_value: object = _point(
                observation.value,
                crs_declarations[member.crs].iri,
                f"observation {observation.reference}",
            )
        else:
            if isinstance(observation.value, GeometryLiteral):
                raise PulseModelError(
                    f"observation {observation.reference} does not accept geometry"
                )
            if accuracy_m is not None:
                # Accuracy is expressed in metres, so it means nothing for a
                # scalar.  Refused rather than silently reinterpreted.
                raise PulseModelError(
                    f"observation {observation.reference} declares an accuracy, "
                    f"which is expressed in metres and applies to positions"
                )
            _validate_scalar(
                observation.value,
                member.type_name,
                f"observation {observation.reference}",
            )
            observed_value = observation.value
        try:
            world.record_observation(
                LocationObservation(
                    observation.reference.owner,
                    observed_value,
                    observed_at,
                    observation.source,
                    observation.confidence,
                    accuracy_m,
                    property_name=observation.reference.member,
                )
            )
        except ValueError as error:
            raise PulseModelError(
                f"invalid observation for {observation.reference}: {error}"
            ) from error

    constraint_declarations = _index_unique(document.constraints, "constraint")
    constraints: list[GeofenceConstraint] = []
    for name, declaration in constraint_declarations.items():
        entity_name = _require_instance_reference(
            declaration.reference, instances, instance_entities, readable_members
        )
        if declaration.predicate not in {"inside", "coveredBy"}:
            raise PulseModelError(
                f"constraint {name!r} has unsupported predicate {declaration.predicate!r}"
            )
        if declaration.region in numeric_zones:
            zone = numeric_zones[declaration.region]
            if zone_entities[declaration.region] != entity_name:
                raise PulseModelError(
                    f"constraint {name!r} uses zone {declaration.region!r} declared "
                    f"over {zone_entities[declaration.region]!r}, not {entity_name!r}"
                )
            if zone.member != declaration.reference.member:
                raise PulseModelError(
                    f"constraint {name!r} targets "
                    f"{declaration.reference.member!r} but zone "
                    f"{declaration.region!r} observes {zone.member!r}"
                )
        elif declaration.region in regions:
            if spatial_members.get(entity_name) != declaration.reference.member:
                raise PulseModelError(
                    f"constraint target {declaration.reference} is not a Point property"
                )
            if (
                world.positions[declaration.reference.owner].crs
                != regions[declaration.region].crs
            ):
                raise PulseModelError(
                    f"constraint {name!r} compares geometries in different CRSs"
                )
        else:
            raise PulseModelError(
                f"constraint {name!r} references unknown region {declaration.region!r}"
            )
        while_state = None
        if declaration.while_reference is not None:
            reference = declaration.while_reference
            if reference.owner != entity_name:
                raise PulseModelError(
                    f"constraint {name!r} guard must reference entity {entity_name!r}"
                )
            if state_members.get(entity_name) != reference.member:
                raise PulseModelError(
                    f"constraint {name!r} guard is not the entity state member"
                )
            state = entities[entity_name].states[0]
            if declaration.while_value not in state.values:
                raise PulseModelError(
                    f"constraint {name!r} guard has unknown state "
                    f"{declaration.while_value!r}"
                )
            while_state = declaration.while_value
        constraints.append(
            GeofenceConstraint(
                name,
                declaration.reference.owner,
                declaration.region,
                declaration.predicate,
                while_state,
                property_name=declaration.reference.member,
            )
        )

    #: How a guard term's keyword maps onto a membership atom.  `leaves` is the
    #: negation of `enters`, which is why one vocabulary covers both the
    #: crossing that starts a monitor and the condition that sustains it.
    guard_atoms = {
        "enters": (PREDICATE_COVERED_BY, False),
        "leaves": (PREDICATE_COVERED_BY, True),
        "coveredBy": (PREDICATE_COVERED_BY, False),
        "inside": (PREDICATE_INSIDE, False),
    }

    def _walk_path(reference: Reference, entity_name: str, context: str) -> str:
        """Follow a guard reference's relations, returning the entity reached."""

        current = entity_name
        for step in reference.path:
            target = relation_targets.get((current, step))
            if target is None:
                raise PulseModelError(
                    f"{context} follows {step!r}, which is not a relation of "
                    f"{current!r}"
                )
            current = target
        return current

    def _guard_atom(
        keyword: str,
        reference: Reference,
        region_name: str,
        entity_name: str,
        context: str,
        owner: str,
    ) -> Atom:
        # `owner` names the process itself.  Diagnostics that were phrased
        # against the process before guards could have several terms keep that
        # phrasing, because recorded fault-location evidence quotes them.
        if keyword not in guard_atoms:
            raise PulseModelError(f"{context} uses unsupported term {keyword!r}")
        predicate, negated = guard_atoms[keyword]
        # The path decides which entity the member is read from; the zone must
        # be declared over that entity, not over the rule's own parameter.
        entity_name = _walk_path(reference, entity_name, context)
        if region_name in numeric_zones:
            zone = numeric_zones[region_name]
            if zone_entities[region_name] != entity_name:
                raise PulseModelError(
                    f"{context} uses zone {region_name!r} declared over "
                    f"{zone_entities[region_name]!r}, not {entity_name!r}"
                )
            if zone.member != reference.member:
                raise PulseModelError(
                    f"{context} observes {reference.member!r} but zone "
                    f"{region_name!r} observes {zone.member!r}"
                )
            if predicate not in zone.domain.supported_predicates():
                raise PulseModelError(
                    f"{context} uses predicate {predicate!r}, which domain "
                    f"{zone.domain.name!r} does not support"
                )
            return Atom(reference.member, region_name, predicate, negated, reference.path)
        if region_name not in regions:
            raise PulseModelError(f"{owner} references unknown region {region_name!r}")
        if spatial_members.get(entity_name) != reference.member:
            raise PulseModelError(f"{context} is not a Point property")
        spatial_member = next(
            item
            for item in entities[entity_name].properties
            if item.name == reference.member
        )
        assert spatial_member.crs is not None
        if crs_declarations[spatial_member.crs].iri != regions[region_name].crs:
            raise PulseModelError(f"{owner} compares geometries in different CRSs")
        return Atom(reference.member, region_name, predicate, negated, reference.path)

    process_declarations = _index_unique(document.processes, "process")
    rules: list[GeofenceRule] = []
    for name, declaration in process_declarations.items():
        if declaration.entity not in entities:
            raise PulseModelError(
                f"process {name!r} references unknown entity {declaration.entity!r}"
            )
        if declaration.event not in {"enters", "leaves"}:
            raise PulseModelError(
                f"process {name!r} requires an enters or leaves event"
            )
        if declaration.guard_reference.owner != declaration.parameter:
            raise PulseModelError(
                f"process {name!r} guard must use parameter {declaration.parameter!r}"
            )
        atoms = [
            _guard_atom(
                declaration.event,
                declaration.guard_reference,
                declaration.region,
                declaration.entity,
                f"process {name!r} guard",
                f"process {name!r}",
            )
        ]
        for position, term in enumerate(declaration.extra_terms, 2):
            if term.reference.owner != declaration.parameter:
                raise PulseModelError(
                    f"process {name!r} guard term {position} must use parameter "
                    f"{declaration.parameter!r}"
                )
            atoms.append(
                _guard_atom(
                    term.predicate,
                    term.reference,
                    term.region,
                    declaration.entity,
                    f"process {name!r} guard term {position}",
                    f"process {name!r} guard term {position}",
                )
            )
        condition = Condition(tuple(atoms))
        transition = declaration.transition_reference
        if transition.owner != declaration.parameter:
            raise PulseModelError(
                f"process {name!r} transition must use parameter "
                f"{declaration.parameter!r}"
            )
        state = all_state_members.get(declaration.entity, {}).get(transition.member)
        if state is None:
            raise PulseModelError(f"process {name!r} transition is not a state member")
        if declaration.from_state not in state.values or declaration.to_state not in state.values:
            raise PulseModelError(f"process {name!r} uses a state outside {state.values!r}")
        for instance_name, instance_entity in instance_entities.items():
            if instance_entity == declaration.entity:
                rules.append(
                    GeofenceRule(
                        f"{name}@{instance_name}",
                        EventKind(declaration.event),
                        instance_name,
                        declaration.region,
                        declaration.from_state,
                        declaration.to_state,
                        _duration_seconds(declaration.duration),
                        condition,
                        transition.member,
                    )
                )

    scenario_declarations = _index_unique(document.scenarios, "scenario")
    scenarios: dict[str, CompiledScenario] = {}
    for name, declaration in scenario_declarations.items():
        moves: list[tuple[str, Point]] = []
        actions: list[tuple[str, str, object]] = []
        for assumption in declaration.assumptions:
            if derived_names.get(assumption.reference.member) is not None:
                raise PulseModelError(
                    f"scenario {name!r} assumes {assumption.reference}, which is a "
                    f"signal: its value follows from its inputs, so assume those "
                    f"instead"
                )
            entity_name = _require_instance_reference(
                assumption.reference, instances, instance_entities, entity_members
            )
            member = next(
                (
                    item
                    for item in entities[entity_name].properties
                    if item.name == assumption.reference.member
                ),
                None,
            )
            if member is None:
                state = next(
                    (
                        item
                        for item in entities[entity_name].states
                        if item.name == assumption.reference.member
                    ),
                    None,
                )
                if state is None:
                    raise PulseModelError(
                        f"scenario {name!r} assumption {assumption.reference} is not a "
                        f"member of {entity_name!r}"
                    )
                if assumption.value not in state.values:
                    raise PulseModelError(
                        f"scenario {name!r} assumption {assumption.reference} must be "
                        f"one of {state.values!r}"
                    )
                actions.append(
                    (assumption.reference.owner, state.name, assumption.value)
                )
                continue
            if spatial_members.get(entity_name) == assumption.reference.member:
                if not isinstance(assumption.value, GeometryLiteral):
                    raise PulseModelError(
                        f"scenario assumption {assumption.reference} requires a Point"
                    )
                assert member.crs is not None
                point = _point(
                    assumption.value,
                    crs_declarations[member.crs].iri,
                    f"scenario {name!r} assumption {assumption.reference}",
                )
                moves.append((assumption.reference.owner, point))
                actions.append((assumption.reference.owner, member.name, point))
                continue
            if member.type_name not in _NUMERIC_TYPES:
                raise PulseModelError(
                    f"scenario {name!r} assumption {assumption.reference} targets "
                    f"{member.type_name}, which no domain can sample"
                )
            if isinstance(assumption.value, GeometryLiteral):
                raise PulseModelError(
                    f"scenario assumption {assumption.reference} does not accept geometry"
                )
            _validate_scalar(
                assumption.value,
                member.type_name,
                f"scenario {name!r} assumption {assumption.reference}",
            )
            actions.append(
                (assumption.reference.owner, member.name, assumption.value)
            )
        for question in declaration.questions:
            entity_name = _require_instance_reference(
                question.reference, instances, instance_entities, readable_members
            )
            if isinstance(question, SpatialQuestion):
                if question.predicate not in {"inside", "coveredBy"}:
                    raise PulseModelError(
                        f"scenario {name!r} has unsupported predicate "
                        f"{question.predicate!r}"
                    )
                if question.region in numeric_zones:
                    zone = numeric_zones[question.region]
                    if zone_entities[question.region] != entity_name:
                        raise PulseModelError(
                            f"scenario question {question} uses zone "
                            f"{question.region!r} declared over "
                            f"{zone_entities[question.region]!r}, not {entity_name!r}"
                        )
                    if zone.member != question.reference.member:
                        raise PulseModelError(
                            f"scenario question {question} targets "
                            f"{question.reference.member!r} but zone "
                            f"{question.region!r} observes {zone.member!r}"
                        )
                elif question.region in regions:
                    if spatial_members.get(entity_name) != question.reference.member:
                        raise PulseModelError(
                            f"scenario question {question} is not over a Point property"
                        )
                    if (
                        world.positions[question.reference.owner].crs
                        != regions[question.region].crs
                    ):
                        raise PulseModelError(
                            f"scenario question {question} compares different CRSs"
                        )
                else:
                    raise PulseModelError(
                        f"scenario {name!r} references unknown region {question.region!r}"
                    )
            elif not isinstance(question, ValueQuestion):
                raise PulseModelError(f"unsupported question in scenario {name!r}")
        scenarios[name] = CompiledScenario(declaration, tuple(moves), tuple(actions))

    return CompiledModel(
        document,
        world,
        tuple(rules),
        tuple(constraints),
        scenarios,
        instance_entities,
        spatial_members,
        state_members,
        instance_values,
    )


def compile_pulse(source: str, source_name: str = "<string>") -> CompiledModel:
    """Parse, resolve, and validate PULSE-S source text."""

    return compile_document(parse_pulse(source, source_name))


def load_pulse(path: str | Path) -> CompiledModel:
    """Load a UTF-8 PULSE-S document from disk and compile it."""

    source_path = Path(path)
    return compile_pulse(source_path.read_text(encoding="utf-8"), str(source_path))
