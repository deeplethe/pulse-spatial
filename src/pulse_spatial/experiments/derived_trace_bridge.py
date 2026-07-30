"""Derived-member observable-trace bridge between the Python and Lean kernels.

The rule's condition names only the derived member, while every sample is of its
input. A runtime that filtered on the named member alone would skip every sample
and emit nothing, so this grid tests the dependency closure specifically rather
than incidentally.

The Lean kernel works on membership bits. Here the bits are produced by a real
`difference` over real values, so agreement means the value-level derivation and
the bit-level kernel describe the same lifecycle rather than merely being
configured to match.
"""

from __future__ import annotations

import argparse
import itertools
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..conditions import Atom, Condition
from ..derived import DerivationSet, difference
from ..domains import Interval
from ..model import STATE_ROLE, SpatialWorld, Zone
from ..runtime import EventKind, GeofenceRule, TemporalSpatialRuntime


DEFAULT_LEAN_FIXTURE = Path("formal/lean/generated-derived-traces.json")

_SUBJECT = "subject"
_INPUT = "a"
_OFFSET = "b"
_DERIVED = "d"
_INPUT_ZONE = 10
_DERIVED_ZONE = 11
_STATE_IDS = {"s0": 0, "s1": 1, "s2": 2}

#: `d = a - b` with `b` fixed, so choosing `a` fixes both bits at once. Every
#: combination is reachable, which is what makes the grid complete rather than
#: a subset dictated by the coupling.
_OFFSET_VALUE = 0.5
_INPUT_ZONE_SPEC = Interval(0.0, 1.0)
_DERIVED_ZONE_SPEC = Interval(-1000.0, 0.0)

#: (input inside, derived inside) -> a value realizing both.
_REALIZE = {
    (True, True): 0.2,    # in [0,1];  0.2-0.5 = -0.3 <= 0
    (True, False): 0.8,   # in [0,1];  0.8-0.5 =  0.3 >  0
    (False, True): -5.0,  # outside;  -5.0-0.5 = -5.5 <= 0
    (False, False): 5.0,  # outside;   5.0-0.5 =  4.5 >  0
}

_BREACH = Condition(
    (Atom(_DERIVED, str(_DERIVED_ZONE), "coveredBy", negated=True),)
)


def _world(input_inside: bool, derived_inside: bool) -> SpatialWorld:
    world = SpatialWorld(
        zones={
            str(_INPUT_ZONE): Zone(str(_INPUT_ZONE), _INPUT_ZONE_SPEC, member=_INPUT),
            str(_DERIVED_ZONE): Zone(
                str(_DERIVED_ZONE), _DERIVED_ZONE_SPEC, member=_DERIVED
            ),
        },
        values={
            (_SUBJECT, _INPUT): _REALIZE[(input_inside, derived_inside)],
            (_SUBJECT, _OFFSET): _OFFSET_VALUE,
            (_SUBJECT, "state"): "s0",
        },
        roles={(_SUBJECT, STATE_ROLE): "state"},
        derivations=DerivationSet([difference(_DERIVED, _INPUT, _OFFSET)]),
    )
    world.derivations.recompute(world.values, _SUBJECT)
    return world


def _rules(immediate: bool) -> list[GeofenceRule]:
    rules = [
        GeofenceRule(
            name="0",
            kind=EventKind.LEAVES,
            subject=_SUBJECT,
            region=str(_DERIVED_ZONE),
            from_state="s0",
            to_state="s2",
            minimum_duration_seconds=2.0,
            condition=_BREACH,
        )
    ]
    if immediate:
        rules.append(
            GeofenceRule(
                name="1",
                kind=EventKind.LEAVES,
                subject=_SUBJECT,
                region=str(_DERIVED_ZONE),
                from_state="s0",
                to_state="s1",
                condition=_BREACH,
            )
        )
    return rules


def _sustained(event, origin: datetime) -> dict[str, object]:
    return {
        "kind": "sustained",
        "subject": 0,
        "region": _DERIVED_ZONE,
        "effectiveAt": int((event.effective_at - origin).total_seconds()),
        "emittedAt": int((event.emitted_at - origin).total_seconds()),
    }


def _run_case(
    initial_input: bool,
    initial_derived: bool,
    first_input: bool,
    first_derived: bool,
    second_input: bool,
    second_derived: bool,
    immediate: bool,
) -> dict[str, object]:
    origin = datetime(2026, 7, 30, tzinfo=UTC)
    world = _world(initial_input, initial_derived)
    runtime = TemporalSpatialRuntime(world, origin, _rules(immediate))
    trace: list[dict[str, object]] = []
    for offset, bits in (
        (1, (first_input, first_derived)),
        (2, (second_input, second_derived)),
    ):
        step = runtime.update_at(
            _SUBJECT, _INPUT, _REALIZE[bits], origin + timedelta(seconds=offset)
        )
        trace.extend(_sustained(event, origin) for event in step.sustained)
    trace.extend(
        _sustained(event, origin)
        for event in runtime.advance_to(origin + timedelta(seconds=3))
    )
    return {
        "initialInput": initial_input,
        "initialDerived": initial_derived,
        "firstInput": first_input,
        "firstDerived": first_derived,
        "secondInput": second_input,
        "secondDerived": second_derived,
        "immediate": immediate,
        "status": "ok",
        "finalState": _STATE_IDS[world.states[_SUBJECT]],
        "pending": runtime.pending_count,
        "trace": trace,
    }


def generated_python_traces() -> dict[str, object]:
    cases = [
        _run_case(*combination)
        for combination in itertools.product((False, True), repeat=7)
    ]
    return {"schemaVersion": 1, "caseCount": len(cases), "cases": cases}


def compare_with_lean(path: str | Path = DEFAULT_LEAN_FIXTURE) -> dict[str, object]:
    lean = json.loads(Path(path).read_text(encoding="utf-8"))
    python = generated_python_traces()
    mismatches = [
        index
        for index, (lean_case, python_case) in enumerate(
            zip(lean["cases"], python["cases"], strict=True)
        )
        if lean_case != python_case
    ]
    return {
        "leanCaseCount": lean["caseCount"],
        "pythonCaseCount": python["caseCount"],
        "exactMatches": python["caseCount"] - len(mismatches),
        "mismatchIndexes": mismatches,
        "allExact": lean == python,
        "claimBoundary": (
            "Exact correspondence of the condition-driven lifecycle over the "
            "declared 128-case grid, where every sample is of an input and the "
            "rule reads only the member derived from it. The Python bits come "
            "from a real difference over values; the Lean kernel takes them as "
            "given. Not a general refinement theorem."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare generated derived-member traces with the Lean fixture."
    )
    parser.add_argument("--lean-fixture", default=str(DEFAULT_LEAN_FIXTURE))
    parser.add_argument("--require-exact", action="store_true")
    arguments = parser.parse_args()
    result = compare_with_lean(arguments.lean_fixture)
    print(json.dumps(result, indent=2))
    if arguments.require_exact and not result["allExact"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
