"""Multi-signal observable-trace bridge between the Python and Lean kernels.

The existing bridge covers one spatial signal per subject.  This one covers the
condition-driven lifecycle a conjunctive guard needs: two members carry one zone
each, one duration rule requires both to be outside, and every case varies the
initial bits, which member each of two samples touches and to what value, and
whether an immediate rule is present.

The compared surface is the condition lifecycle: final state, live monitor
count, and emitted sustained events.  Per-zone instantaneous crossings are a
single-signal fact already covered by the spatial grid in
:mod:`pulse_spatial.experiments.lean_trace_bridge`, and the Lean signal kernel
deliberately does not re-derive them.
"""

from __future__ import annotations

import argparse
import itertools
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..conditions import Atom, Condition
from ..domains import Interval
from ..model import STATE_ROLE, SpatialWorld, Zone
from ..runtime import EventKind, GeofenceRule, TemporalSpatialRuntime


DEFAULT_LEAN_FIXTURE = Path("formal/lean/generated-signal-traces.json")

#: Lean identifiers mapped onto the Python model.
_MEMBER_A = "a"
_MEMBER_B = "b"
_ZONE_A = 10
_ZONE_B = 11
_SUBJECT = "subject"
_STATE_IDS = {"s0": 0, "s1": 1, "s2": 2}

#: A membership bit expressed as a numeric value: inside the unit interval or
#: well outside it.  The domain is irrelevant to the condition algebra, which is
#: precisely the point of comparing at this level.
_UNIT = Interval(0.0, 1.0)
_INSIDE = 0.5
_OUTSIDE = 5.0

_BREACH = Condition(
    (
        Atom(_MEMBER_A, str(_ZONE_A), "coveredBy", negated=True),
        Atom(_MEMBER_B, str(_ZONE_B), "coveredBy", negated=True),
    )
)


def _value(inside: bool) -> float:
    return _INSIDE if inside else _OUTSIDE


def _world(initial_a: bool, initial_b: bool) -> SpatialWorld:
    return SpatialWorld(
        zones={
            str(_ZONE_A): Zone(str(_ZONE_A), _UNIT, member=_MEMBER_A),
            str(_ZONE_B): Zone(str(_ZONE_B), _UNIT, member=_MEMBER_B),
        },
        values={
            (_SUBJECT, _MEMBER_A): _value(initial_a),
            (_SUBJECT, _MEMBER_B): _value(initial_b),
            (_SUBJECT, "state"): "s0",
        },
        roles={(_SUBJECT, STATE_ROLE): "state"},
    )


def _rules(immediate: bool) -> list[GeofenceRule]:
    rules = [
        GeofenceRule(
            name="0",
            kind=EventKind.LEAVES,
            subject=_SUBJECT,
            region=str(_ZONE_A),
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
                region=str(_ZONE_A),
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
        "region": _ZONE_A,
        "effectiveAt": int((event.effective_at - origin).total_seconds()),
        "emittedAt": int((event.emitted_at - origin).total_seconds()),
    }


def _run_case(
    initial_a: bool,
    initial_b: bool,
    first_member_is_b: bool,
    first_inside: bool,
    second_member_is_b: bool,
    second_inside: bool,
    immediate: bool,
) -> dict[str, object]:
    origin = datetime(2026, 7, 21, tzinfo=UTC)
    world = _world(initial_a, initial_b)
    runtime = TemporalSpatialRuntime(world, origin, _rules(immediate))
    trace: list[dict[str, object]] = []
    samples = (
        (1, _MEMBER_B if first_member_is_b else _MEMBER_A, first_inside),
        (2, _MEMBER_B if second_member_is_b else _MEMBER_A, second_inside),
    )
    for offset, member, inside in samples:
        step = runtime.update_at(
            _SUBJECT, member, _value(inside), origin + timedelta(seconds=offset)
        )
        trace.extend(_sustained(event, origin) for event in step.sustained)
    # The horizon stops at 3 on purpose: a monitor started by the first sample
    # has deadline 3 and fires, while one started by the second has deadline 4
    # and is still live at the end, so the pending count discriminates.
    trace.extend(
        _sustained(event, origin)
        for event in runtime.advance_to(origin + timedelta(seconds=3))
    )
    return {
        "initialA": initial_a,
        "initialB": initial_b,
        "firstMemberIsB": first_member_is_b,
        "firstInside": first_inside,
        "secondMemberIsB": second_member_is_b,
        "secondInside": second_inside,
        "immediate": immediate,
        "status": "ok",
        "finalState": _STATE_IDS[world.states[_SUBJECT]],
        "pending": runtime.pending_count,
        "trace": trace,
    }


def generated_python_traces() -> dict[str, object]:
    """Execute the full 2^7 multi-signal grid with the production runtime."""

    cases = [_run_case(*combination) for combination in itertools.product((False, True), repeat=7)]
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
            "Exact correspondence of the condition-driven lifecycle -- final "
            "state, live monitor count, and sustained emissions -- over the "
            "declared 128-case two-signal grid. Per-zone instantaneous "
            "crossings are covered by the spatial grid and are not re-derived "
            "here, and neither grid is a general refinement theorem."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare generated multi-signal Python traces with the Lean fixture."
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
