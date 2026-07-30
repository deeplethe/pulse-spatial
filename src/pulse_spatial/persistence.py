"""Snapshot and restore, so a restart resumes instead of starting over.

The runtime now holds enough state that losing it is not a small matter: pending
monitors, retained window samples, crossing counts, running totals, the clock,
and the membership bits a deadband depends on. A restart without them does not
merely forget history, it silently changes behaviour -- a monitor that was nine
minutes into a ten-minute deadline simply never fires.

What a snapshot holds is the **configuration**, not the program. Zones, rules,
derivations and windows come from compiling the source and are not written out;
a restore recompiles the model and puts the state back into it. That keeps
snapshots small and, more importantly, keeps the model in one place instead of
two that can disagree.

Restoring into a different model is refused rather than attempted. The snapshot
carries a fingerprint of the model's shape, and a mismatch names what differs:
silently resuming a monitor whose rule has changed would produce a trace no
version of the source explains.

The property that matters is round-trip equivalence -- snapshotting, restoring,
and continuing must give exactly what continuing without the restart gives --
and `tests/test_persistence.py` checks it over a stream rather than asserting it.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from .geometry import Point
from .model import Link, SpatialWorld
from .runtime import (
    SustainedEventSpec,
    TemporalSpatialRuntime,
    _PendingSustainedEvent,
)

SCHEMA_VERSION = 1


class SnapshotError(ValueError):
    """Raised when a snapshot cannot be restored into the given model."""


def _encode(value: Any) -> Any:
    if isinstance(value, Point):
        return {"~": "point", "x": value.x, "y": value.y, "crs": value.crs}
    if isinstance(value, Link):
        return {"~": "link", "target": value.target}
    if isinstance(value, datetime):
        return {"~": "time", "at": value.isoformat()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise SnapshotError(f"cannot snapshot a value of type {type(value).__name__}")


def _decode(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    kind = value.get("~")
    if kind == "point":
        return Point(value["x"], value["y"], value["crs"])
    if kind == "link":
        return Link(value["target"])
    if kind == "time":
        return datetime.fromisoformat(value["at"])
    raise SnapshotError(f"unknown encoded value {value!r}")


def _key(pair: tuple[str, ...]) -> str:
    return "|".join(pair)


def _unkey(text: str) -> tuple[str, ...]:
    return tuple(text.split("|"))


def model_fingerprint(runtime: TemporalSpatialRuntime) -> str:
    """A digest of the model's shape, not of its state.

    Covers what a restored state is interpreted against: the zones it holds bits
    for, the rules whose monitors it carries, and the derived and windowed
    members whose values it stores.
    """

    world = runtime.world
    parts = [
        # The spec is part of the shape, not decoration: a restored membership
        # bit is interpreted against these bounds, so moving them changes what
        # the bit means even though the zone still has its name.
        "zones:"
        + ",".join(
            sorted(
                f"{name}={zone.member}:{zone.spec!r}"
                for name, zone in world.zones.items()
            )
        ),
        "rules:" + ",".join(sorted(rule.name for rule in runtime.rules)),
        "specs:" + ",".join(sorted(item.name for item in runtime.specifications)),
        "derived:" + ",".join(sorted(world.derivations.names)),
        "windows:" + ",".join(sorted(world.windows.names)),
    ]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:32]


def snapshot(runtime: TemporalSpatialRuntime) -> dict[str, Any]:
    """Capture everything a restart would otherwise lose."""

    world = runtime.world
    return {
        "schemaVersion": SCHEMA_VERSION,
        "model": model_fingerprint(runtime),
        "clock": runtime.current_time.isoformat(),
        "values": {_key(key): _encode(value) for key, value in world.values.items()},
        "roles": {_key(key): value for key, value in world.roles.items()},
        "history": {
            _key(key): [_encode(value), at.isoformat()]
            for key, (value, at) in world.history.items()
        },
        "windowEntries": {
            _key(key): [at.isoformat() for at in stamps]
            for key, stamps in world.window_entries.items()
        },
        "windowSamples": {
            _key(key): [[at.isoformat(), value] for at, value in samples]
            for key, samples in world.window_samples.items()
        },
        "totalMarks": {
            _key(key): at.isoformat() for key, at in world.total_marks.items()
        },
        "membershipBits": {
            _key(key): held for key, held in world.membership_bits.items()
        },
        "observations": [
            {
                "subject": item.subject,
                "value": _encode(item.value),
                "observedAt": item.observed_at.isoformat(),
                "source": item.source,
                "confidence": item.confidence,
                "accuracyMetres": item.accuracy_m,
                "member": item.property_name,
            }
            for item in world.observations
        ],
        "pending": [
            {
                "name": pending.specification.name,
                "startedAt": pending.started_at.isoformat(),
            }
            for pending in runtime._pending.values()
        ],
    }


def restore(runtime: TemporalSpatialRuntime, state: dict[str, Any]) -> None:
    """Put a snapshot back into a freshly compiled runtime, in place.

    The runtime must come from the same source; a different one is refused,
    because a monitor resumed against a changed rule would produce a trace no
    version of the source explains.
    """

    if state.get("schemaVersion") != SCHEMA_VERSION:
        raise SnapshotError(
            f"snapshot schema {state.get('schemaVersion')!r} is not "
            f"{SCHEMA_VERSION}"
        )
    expected = model_fingerprint(runtime)
    if state.get("model") != expected:
        raise SnapshotError(
            "snapshot was taken against a different model "
            f"({state.get('model')} != {expected}); recompile the source it was "
            "taken from, or discard the snapshot"
        )

    world = runtime.world
    world.values.clear()
    world.values.update(
        {_unkey(key): _decode(value) for key, value in state["values"].items()}
    )
    world.roles.clear()
    world.roles.update({_unkey(key): value for key, value in state["roles"].items()})
    world.history.clear()
    world.history.update(
        {
            _unkey(key): (_decode(value), datetime.fromisoformat(at))
            for key, (value, at) in state["history"].items()
        }
    )
    world.window_entries.clear()
    world.window_entries.update(
        {
            _unkey(key): [datetime.fromisoformat(at) for at in stamps]
            for key, stamps in state["windowEntries"].items()
        }
    )
    world.window_samples.clear()
    world.window_samples.update(
        {
            _unkey(key): [(datetime.fromisoformat(at), value) for at, value in samples]
            for key, samples in state["windowSamples"].items()
        }
    )
    world.total_marks.clear()
    world.total_marks.update(
        {
            _unkey(key): datetime.fromisoformat(at)
            for key, at in state["totalMarks"].items()
        }
    )
    world.membership_bits.clear()
    world.membership_bits.update(
        {_unkey(key): held for key, held in state["membershipBits"].items()}
    )

    from .model import LocationObservation

    world.observations.clear()
    world.observations.extend(
        LocationObservation(
            item["subject"],
            _decode(item["value"]),
            datetime.fromisoformat(item["observedAt"]),
            item["source"],
            item["confidence"],
            item["accuracyMetres"],
            property_name=item["member"],
        )
        for item in state["observations"]
    )

    specifications = {item.name: item for item in runtime.specifications}
    runtime._pending.clear()
    for entry in state["pending"]:
        specification: SustainedEventSpec | None = specifications.get(entry["name"])
        if specification is None:
            raise SnapshotError(
                f"snapshot holds a monitor for {entry['name']!r}, which this "
                f"model does not declare"
            )
        runtime._pending[entry["name"]] = _PendingSustainedEvent(
            specification,
            datetime.fromisoformat(entry["startedAt"]),
            runtime._rules_by_specification.get(entry["name"]),
        )
    runtime.current_time = datetime.fromisoformat(state["clock"])


def dumps(runtime: TemporalSpatialRuntime) -> str:
    """A snapshot as sorted JSON, so two equal states compare equal as text."""

    return json.dumps(snapshot(runtime), sort_keys=True, indent=2) + "\n"


def loads(runtime: TemporalSpatialRuntime, text: str) -> None:
    restore(runtime, json.loads(text))
