"""Deterministic standards-oriented RDF projections for PULSE-S."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import quote, urlsplit

from .geometry import Geometry, Point, Polygon, to_geosparql_wkt
from .model import (
    POSITION_ROLE,
    STATE_ROLE,
    GeofenceConstraint,
    Link,
    LocationObservation,
    SpatialWorld,
)


DEFAULT_BASE_IRI = "https://w3id.org/pulse-spatial/resource"
_GEO = "http://www.opengis.net/ont/geosparql#"
_GEOF = "http://www.opengis.net/def/function/geosparql/"
_PULSE = "https://w3id.org/pulse-spatial/vocab#"
_SH = "http://www.w3.org/ns/shacl#"
_SOSA = "http://www.w3.org/ns/sosa/"
_TIME = "http://www.w3.org/2006/time#"
_XSD = "http://www.w3.org/2001/XMLSchema#"


@dataclass(frozen=True, slots=True)
class ProjectionBundle:
    data_graph: str
    shapes_graph: str


@dataclass(frozen=True, slots=True)
class ProjectionPaths:
    data_graph: Path
    shapes_graph: Path


def _validate_base_iri(base_iri: str) -> None:
    invalid_character = any(
        character.isspace() or character in '<>"{}|\\^`'
        for character in base_iri
    )
    if not base_iri or invalid_character or not urlsplit(base_iri).scheme:
        raise ValueError(f"Invalid base IRI: {base_iri!r}")


def _iri(base_iri: str, kind: str, name: str) -> str:
    _validate_base_iri(base_iri)
    return f"{base_iri.rstrip('/')}/{kind}/{quote(name, safe='')}"


def _string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _number(value: float) -> str:
    return format(value, ".15g")


def _block(subject: str, predicates: Iterable[str]) -> str:
    values = tuple(predicates)
    return f"<{subject}> " + " ;\n  ".join(values) + " .\n"


def _feature_block(
    base_iri: str,
    kind: str,
    name: str,
    geometry: Geometry,
    *,
    include_modal_annotation: bool = False,
    include_sosa_type: bool = False,
) -> str:
    feature = _iri(base_iri, kind, name)
    geometry_iri = f"{feature}/geometry"
    feature_types = "geo:Feature"
    if include_sosa_type:
        feature_types += ", sosa:FeatureOfInterest"
    geometry_predicates = [
        "a geo:Geometry",
        f"geo:asWKT {_string(to_geosparql_wkt(geometry))}^^geo:wktLiteral",
    ]
    if include_modal_annotation:
        geometry_predicates.append("pulse:modality pulse:Asserted")
    return _block(
        feature,
        (f"a {feature_types}", f"geo:hasGeometry <{geometry_iri}>"),
    ) + _block(geometry_iri, geometry_predicates)


def _observation_block(
    observation: LocationObservation,
    index: int,
    base_iri: str,
) -> str:
    observation_iri = _iri(base_iri, "observation", f"{index:04d}")
    result_iri = f"{observation_iri}/result"
    feature_iri = _iri(base_iri, "instance", observation.subject)
    property_iri = _iri(base_iri, "property", observation.property_name)
    sensor_iri = _iri(base_iri, "sensor", observation.source)
    predicates = [
        "a sosa:Observation",
        f"sosa:hasFeatureOfInterest <{feature_iri}>",
        f"sosa:observedProperty <{property_iri}>",
        f"sosa:madeBySensor <{sensor_iri}>",
        f"sosa:hasResult <{result_iri}>",
        f"sosa:resultTime {_string(observation.observed_at.isoformat())}^^xsd:dateTime",
        "pulse:modality pulse:Observed",
    ]
    if observation.confidence is not None:
        predicates.append(
            f'pulse:confidence "{_number(observation.confidence)}"^^xsd:decimal'
        )
    if observation.accuracy_m is not None:
        predicates.append(
            f'pulse:accuracyMetres "{_number(observation.accuracy_m)}"^^xsd:decimal'
        )
    # SOSA is domain-neutral, so only the result changes shape: a position is a
    # GeoSPARQL geometry, anything else is a typed literal.
    if isinstance(observation.value, (Point, Polygon)):
        result = (
            "a geo:Geometry, sosa:Result",
            f"geo:asWKT {_string(to_geosparql_wkt(observation.value))}^^geo:wktLiteral",
        )
    else:
        result = (
            "a sosa:Result",
            f"pulse:value {_literal(observation.value)}",
        )
    return _block(observation_iri, predicates) + _block(result_iri, result)


def _observation_resources(world: SpatialWorld, base_iri: str) -> str:
    properties = sorted(
        {observation.property_name for observation in world.observations}
    )
    sensors = sorted({observation.source for observation in world.observations})
    features = sorted({observation.subject for observation in world.observations})
    blocks = [
        _block(
            _iri(base_iri, "property", property_name),
            ("a sosa:Property",),
        )
        for property_name in properties
    ]
    blocks.extend(
        _block(_iri(base_iri, "sensor", sensor), ("a sosa:Sensor",))
        for sensor in sensors
    )
    blocks.extend(
        _block(
            _iri(base_iri, "instance", feature),
            ("a sosa:FeatureOfInterest",),
        )
        for feature in features
    )
    return "\n".join(blocks)


def _observation_graph(world: SpatialWorld, base_iri: str) -> str:
    blocks = [_observation_resources(world, base_iri)]
    blocks.extend(
        _observation_block(observation, index, base_iri)
        for index, observation in enumerate(world.observations, start=1)
    )
    return "\n".join(block for block in blocks if block)


def project_geosparql(
    world: SpatialWorld,
    base_iri: str = DEFAULT_BASE_IRI,
) -> str:
    """Project asserted regions and positions to a GeoSPARQL Turtle graph."""

    _validate_base_iri(base_iri)
    blocks = [f"@prefix geo: <{_GEO}> .\n"]
    blocks.extend(
        _feature_block(base_iri, "region", name, geometry)
        for name, geometry in sorted(world.regions.items())
    )
    blocks.extend(
        _feature_block(base_iri, "instance", name, geometry)
        for name, geometry in sorted(world.positions.items())
    )
    return "\n".join(blocks)


def project_sosa(
    world: SpatialWorld,
    base_iri: str = DEFAULT_BASE_IRI,
) -> str:
    """Project evidence records using SOSA with PULSE-S quality annotations."""

    _validate_base_iri(base_iri)
    prefixes = (
        f"@prefix geo: <{_GEO}> .\n"
        f"@prefix pulse: <{_PULSE}> .\n"
        f"@prefix sosa: <{_SOSA}> .\n"
        f"@prefix xsd: <{_XSD}> .\n"
    )
    graph = _observation_graph(world, base_iri)
    return prefixes if not graph else f"{prefixes}\n{graph}"


def _literal(value: object) -> str:
    if isinstance(value, bool):
        return f'"{str(value).lower()}"^^xsd:boolean'
    if isinstance(value, int):
        return f'"{value}"^^xsd:integer'
    if isinstance(value, float):
        return f'"{_number(value)}"^^xsd:decimal'
    return _string(str(value))


def _zone_blocks(world: SpatialWorld, base_iri: str) -> list[str]:
    """Project zones that no standard vocabulary covers.

    Spatial regions keep their GeoSPARQL projection.  A numeric or categorical
    zone has no equivalent standard term, so it is projected as a PULSE-native
    resource rather than being forced into a geometry vocabulary it does not
    belong to.
    """

    blocks: list[str] = []
    for name, zone in sorted(world.zones.items()):
        try:
            domain_name = zone.domain.name
        except Exception:  # pragma: no cover - a zone of an unknown domain
            continue
        if domain_name == "point":
            continue
        predicates = ["a pulse:Zone", f"pulse:domain {_string(domain_name)}"]
        if zone.member is not None:
            predicates.append(f"pulse:observesMember {_string(zone.member)}")
        specification = zone.spec
        if domain_name == "numeric":
            predicates.append(f"pulse:minimum {_literal(float(specification.minimum))}")
            predicates.append(f"pulse:maximum {_literal(float(specification.maximum))}")
            if specification.unit is not None:
                predicates.append(f"pulse:unit {_string(specification.unit)}")
        elif domain_name == "enum":
            predicates.extend(
                f"pulse:admissibleValue {_string(value)}"
                for value in sorted(specification.values)
            )
        blocks.append(_block(_iri(base_iri, "zone", name), predicates))
    return blocks


def _link_blocks(world: SpatialWorld, base_iri: str) -> list[str]:
    """Project relations between instances.

    A relation is the one member that maps onto a standard term directly: it is
    an OWL object property, so it is projected as a plain triple between the two
    instance resources rather than as a PULSE-native signal.
    """

    blocks = []
    for (subject, member), value in sorted(
        (item for item in world.values.items() if isinstance(item[1], Link)),
        key=lambda item: item[0],
    ):
        blocks.append(
            _block(
                _iri(base_iri, "instance", subject),
                (
                    f"<{_iri(base_iri, 'property', member)}> "
                    f"<{_iri(base_iri, 'instance', value.target)}>",
                ),
            )
        )
    return blocks


def _signal_blocks(world: SpatialWorld, base_iri: str) -> list[str]:
    """Project asserted signal values that the role views do not already carry.

    Positions project as GeoSPARQL geometry and states as ``pulse:state``.
    Every other member is an authoritative fact too, so it is projected rather
    than dropped.
    """

    covered = {
        (subject, world.member_for_role(subject, role))
        for subject, _ in world.values
        for role in (POSITION_ROLE, STATE_ROLE)
    }
    blocks = []
    for (subject, member), value in sorted(
        (item for item in world.values.items() if not isinstance(item[1], Link)),
        key=lambda item: item[0],
    ):
        if (subject, member) in covered:
            continue
        blocks.append(
            _block(
                _iri(base_iri, "signal", f"{subject}.{member}"),
                (
                    "a pulse:Signal",
                    f"pulse:subject <{_iri(base_iri, 'instance', subject)}>",
                    f"pulse:member {_string(member)}",
                    f"pulse:value {_literal(value)}",
                    "pulse:modality pulse:Asserted",
                ),
            )
        )
    return blocks


def project_events(events: Iterable[object], base_iri: str = DEFAULT_BASE_IRI) -> str:
    """Project derived events, which no view previously carried.

    Everything else the projection emits is an input: asserted geometry, the
    evidence behind it, the obligations over it. The events a run derives are
    what PULSE uniquely computes, and until now they left the model only as
    Python objects.

    A sustained event has a beginning and an end by construction -- it started
    when its condition began holding and became effective when the deadline was
    reached -- so it projects as an OWL-Time interval rather than as a PULSE
    invention. An instantaneous crossing is a `time:Instant`.
    """

    _validate_base_iri(base_iri)
    prefixes = (
        f"@prefix pulse: <{_PULSE}> .\n"
        f"@prefix time: <{_TIME}> .\n"
        f"@prefix xsd: <{_XSD}> .\n"
    )
    blocks: list[str] = []
    for position, event in enumerate(events, 1):
        event_iri = _iri(base_iri, "event", f"{position:04d}")
        subject_iri = _iri(base_iri, "instance", str(event.subject))
        zone_iri = _iri(base_iri, "zone", str(event.region))
        kind = getattr(event.kind, "value", str(event.kind))
        if not hasattr(event, "specification"):
            instant_iri = f"{event_iri}/at"
            blocks.append(
                _block(
                    event_iri,
                    (
                        "a pulse:Crossing",
                        f"pulse:kind {_string(kind)}",
                        f"pulse:subject <{subject_iri}>",
                        f"pulse:zone <{zone_iri}>",
                        f"time:hasTime <{instant_iri}>",
                    ),
                )
            )
            continue
        interval_iri = f"{event_iri}/interval"
        beginning_iri = f"{interval_iri}/beginning"
        end_iri = f"{interval_iri}/end"
        blocks.append(
            _block(
                event_iri,
                (
                    "a pulse:SustainedEvent",
                    f"pulse:specification {_string(str(event.specification))}",
                    f"pulse:kind {_string(kind)}",
                    f"pulse:subject <{subject_iri}>",
                    f"pulse:zone <{zone_iri}>",
                    f"time:hasTime <{interval_iri}>",
                    f"pulse:emittedAt {_string(event.emitted_at.isoformat())}"
                    "^^xsd:dateTime",
                    f'pulse:durationSeconds "{_number(event.duration_seconds)}"'
                    "^^xsd:decimal",
                ),
            )
            + _block(
                interval_iri,
                (
                    "a time:Interval",
                    f"time:hasBeginning <{beginning_iri}>",
                    f"time:hasEnd <{end_iri}>",
                ),
            )
            + _block(
                beginning_iri,
                (
                    "a time:Instant",
                    f"time:inXSDDateTimeStamp "
                    f"{_string(event.started_at.isoformat())}^^xsd:dateTime",
                ),
            )
            + _block(
                end_iri,
                (
                    "a time:Instant",
                    f"time:inXSDDateTimeStamp "
                    f"{_string(event.effective_at.isoformat())}^^xsd:dateTime",
                ),
            )
        )
    return f"{prefixes}\n" + "\n".join(blocks)


def events_as_jsonl(events: Iterable[object]) -> str:
    """Derived events as one JSON object per line.

    The plainest possible egress: no dependency, appendable to a file, readable
    by anything that consumes a log. Times are ISO 8601 with an offset, as they
    are everywhere else.
    """

    lines = []
    for event in events:
        record: dict[str, object] = {
            "kind": getattr(event.kind, "value", str(event.kind)),
            "subject": event.subject,
            "zone": event.region,
        }
        if hasattr(event, "specification"):
            record.update(
                {
                    "type": "sustained",
                    "specification": event.specification,
                    "startedAt": event.started_at.isoformat(),
                    "effectiveAt": event.effective_at.isoformat(),
                    "emittedAt": event.emitted_at.isoformat(),
                    "durationSeconds": event.duration_seconds,
                }
            )
        else:
            record["type"] = "crossing"
        lines.append(json.dumps(record, sort_keys=True))
    return "".join(line + "\n" for line in lines)


def project_data_graph(
    world: SpatialWorld,
    base_iri: str = DEFAULT_BASE_IRI,
) -> str:
    """Project asserted state and observations into one modal RDF data graph."""

    _validate_base_iri(base_iri)
    prefixes = (
        f"@prefix geo: <{_GEO}> .\n"
        f"@prefix pulse: <{_PULSE}> .\n"
        f"@prefix sosa: <{_SOSA}> .\n"
        f"@prefix xsd: <{_XSD}> .\n"
    )
    blocks = [
        _block(f"{_PULSE}Asserted", ("a pulse:Modality",)),
        _block(f"{_PULSE}Observed", ("a pulse:Modality",)),
    ]
    blocks.extend(
        _feature_block(
            base_iri,
            "region",
            name,
            geometry,
            include_modal_annotation=True,
        )
        for name, geometry in sorted(world.regions.items())
    )
    blocks.extend(
        _feature_block(
            base_iri,
            "instance",
            name,
            geometry,
            include_modal_annotation=True,
            include_sosa_type=True,
        )
        for name, geometry in sorted(world.positions.items())
    )
    blocks.extend(
        _block(
            _iri(base_iri, "instance", name),
            (f"pulse:state {_string(state)}",),
        )
        for name, state in sorted(world.states.items())
    )
    blocks.extend(_zone_blocks(world, base_iri))
    blocks.extend(_link_blocks(world, base_iri))
    blocks.extend(_signal_blocks(world, base_iri))
    observation_graph = _observation_graph(world, base_iri)
    if observation_graph:
        blocks.append(observation_graph)
    return f"{prefixes}\n" + "\n".join(blocks)


def _constraint_query(
    constraint: GeofenceConstraint,
    base_iri: str,
) -> str:
    region_iri = _iri(base_iri, "region", constraint.region)
    function = {
        "inside": "geof:sfWithin",
        # In the executable Point/Polygon fragment, boundary-inclusive point
        # membership is exactly intersection. GeoSPARQL ehCoveredBy is not a
        # drop-in synonym: Apache Jena correctly returns false for a strictly
        # interior point because the Egenhofer relation is boundary-sensitive.
        "coveredBy": "geof:sfIntersects",
    }.get(constraint.predicate)
    if function is None:
        raise ValueError(
            f"Unsupported SHACL spatial predicate: {constraint.predicate!r}"
        )
    state_clause = ""
    if constraint.while_state is not None:
        state_clause = (
            f"  $this pulse:state {_string(constraint.while_state)} .\n"
        )
    return (
        f"PREFIX geo: <{_GEO}>\n"
        f"PREFIX geof: <{_GEOF}>\n"
        f"PREFIX pulse: <{_PULSE}>\n"
        "SELECT $this\n"
        "WHERE {\n"
        "  $this geo:hasGeometry/geo:asWKT ?subjectWkt .\n"
        f"  <{region_iri}> geo:hasGeometry/geo:asWKT ?regionWkt .\n"
        f"{state_clause}"
        f"  FILTER (!{function}(?subjectWkt, ?regionWkt))\n"
        "}"
    )


def project_shacl(
    constraints: Iterable[GeofenceConstraint],
    base_iri: str = DEFAULT_BASE_IRI,
) -> str:
    """Project normative geofences to GeoSPARQL-enabled SHACL-SPARQL."""

    _validate_base_iri(base_iri)
    prefixes = (
        f"@prefix geo: <{_GEO}> .\n"
        f"@prefix pulse: <{_PULSE}> .\n"
        f"@prefix sh: <{_SH}> .\n"
    )
    blocks: list[str] = []
    for constraint in sorted(constraints, key=lambda item: item.name):
        shape_iri = _iri(base_iri, "shape", constraint.name)
        subject_iri = _iri(base_iri, "instance", constraint.subject)
        message = (
            f"PULSE-S constraint {constraint.name} violated: expected "
            f"{constraint.predicate} relation to region {constraint.region}."
        )
        query = _constraint_query(constraint, base_iri)
        blocks.append(
            _block(
                shape_iri,
                (
                    "a sh:NodeShape",
                    f"sh:targetNode <{subject_iri}>",
                    "sh:sparql [\n"
                    "    a sh:SPARQLConstraint ;\n"
                    f"    sh:message {_string(message)} ;\n"
                    f'    sh:select """{query}"""\n'
                    "  ]",
                ),
            )
        )
    return prefixes if not blocks else f"{prefixes}\n" + "\n".join(blocks)


def project_standards(
    world: SpatialWorld,
    constraints: Iterable[GeofenceConstraint] = (),
    base_iri: str = DEFAULT_BASE_IRI,
) -> ProjectionBundle:
    """Create the interoperable data and shapes graphs as one bundle."""

    return ProjectionBundle(
        project_data_graph(world, base_iri),
        project_shacl(constraints, base_iri),
    )


def write_projection_bundle(
    bundle: ProjectionBundle,
    directory: str | Path,
    stem: str = "pulse",
) -> ProjectionPaths:
    """Write UTF-8 Turtle data and shapes graphs to a directory."""

    if not stem or stem in {".", ".."} or any(
        separator in stem for separator in ("/", "\\")
    ):
        raise ValueError(f"Invalid projection file stem: {stem!r}")
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    data_path = target / f"{stem}-data.ttl"
    shapes_path = target / f"{stem}-shapes.ttl"
    data_path.write_text(bundle.data_graph, encoding="utf-8", newline="\n")
    shapes_path.write_text(bundle.shapes_graph, encoding="utf-8", newline="\n")
    return ProjectionPaths(data_path, shapes_path)
