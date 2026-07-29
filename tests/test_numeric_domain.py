"""The temporal kernel must behave identically for a non-spatial signal.

These tests drive the monitor lifecycle with a numeric signal instead of a
position.  Nothing in the runtime is specialised for them: the crossings, the
cancellation rule, the deadline guard, and the ordering contract are the same
code paths the geofence tests exercise.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.domains import (
    PREDICATE_COVERED_BY,
    PREDICATE_INSIDE,
    DomainError,
    Interval,
    NumericDomain,
    domain_for_value,
    membership,
)
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import (
    EventKind,
    GeofenceRule,
    SpatialRuntime,
    TemporalSpatialRuntime,
)

SAFE_RANGE = Interval(2.0, 8.0, unit="Cel")
START = datetime(2026, 7, 19, 8, 0, tzinfo=timezone.utc)


def _world() -> SpatialWorld:
    world = SpatialWorld(
        zones={"SafeRange": Zone("SafeRange", SAFE_RANGE, member="temperature")},
        values={("batch", "temperature"): 5.0, ("batch", "condition"): "Safe"},
        roles={("batch", STATE_ROLE): "condition"},
    )
    return world


class NumericMembershipTests(unittest.TestCase):
    def test_endpoints_are_the_boundary(self):
        self.assertTrue(membership(2.0, SAFE_RANGE, PREDICATE_COVERED_BY))
        self.assertTrue(membership(8.0, SAFE_RANGE, PREDICATE_COVERED_BY))
        self.assertFalse(membership(2.0, SAFE_RANGE, PREDICATE_INSIDE))
        self.assertFalse(membership(8.0, SAFE_RANGE, PREDICATE_INSIDE))
        self.assertTrue(membership(5.0, SAFE_RANGE, PREDICATE_INSIDE))

    def test_domain_resolution_is_by_value_type(self):
        self.assertIsInstance(domain_for_value(5.0), NumericDomain)

    def test_booleans_are_not_numeric_values(self):
        with self.assertRaises(DomainError):
            domain_for_value(True)

    def test_interval_rejects_inverted_bounds(self):
        with self.assertRaises(ValueError):
            Interval(8.0, 2.0)


class NumericCrossingTests(unittest.TestCase):
    def test_leaving_a_range_emits_the_same_event_vocabulary(self):
        runtime = SpatialRuntime(_world())
        events = runtime.update("batch", "temperature", 9.3)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, EventKind.LEAVES)
        self.assertEqual(events[0].region, "SafeRange")

    def test_a_zone_over_another_member_does_not_react(self):
        world = _world()
        world.zones["Unrelated"] = Zone("Unrelated", Interval(0.0, 1.0), member="humidity")
        events = SpatialRuntime(world).update("batch", "temperature", 9.3)
        self.assertEqual([event.region for event in events], ["SafeRange"])

    def test_scenario_isolation_holds_for_numeric_signals(self):
        world = _world()
        runtime = SpatialRuntime(world)
        branch = runtime.world.clone()
        SpatialRuntime(branch).update("batch", "temperature", 9.3)
        self.assertEqual(world.values[("batch", "temperature")], 5.0)
        self.assertEqual(branch.values[("batch", "temperature")], 9.3)


class NumericMonitorTests(unittest.TestCase):
    def _runtime(self) -> TemporalSpatialRuntime:
        rule = GeofenceRule(
            name="SustainedExcursion",
            kind=EventKind.LEAVES,
            subject="batch",
            region="SafeRange",
            from_state="Safe",
            to_state="AtRisk",
            minimum_duration_seconds=600.0,
        )
        return TemporalSpatialRuntime(_world(), START, rules=(rule,))

    def test_deadline_applies_the_guarded_transition(self):
        runtime = self._runtime()
        runtime.update_at("batch", "temperature", 9.3, START)
        self.assertEqual(runtime.pending_count, 1)
        self.assertEqual(runtime.world.states["batch"], "Safe")

        step = runtime.update_at(
            "batch", "temperature", 9.4, START + timedelta(minutes=10)
        )
        self.assertEqual(len(step.sustained), 1)
        self.assertEqual(step.sustained[0].specification, "SustainedExcursion")
        self.assertEqual(runtime.world.states["batch"], "AtRisk")

    def test_returning_into_range_cancels_the_pending_monitor(self):
        runtime = self._runtime()
        runtime.update_at("batch", "temperature", 9.3, START)
        self.assertEqual(runtime.pending_count, 1)

        step = runtime.update_at(
            "batch", "temperature", 5.0, START + timedelta(minutes=4)
        )
        self.assertEqual(runtime.pending_count, 0)
        self.assertEqual(step.sustained, ())

        later = runtime.update_at(
            "batch", "temperature", 5.1, START + timedelta(minutes=30)
        )
        self.assertEqual(later.sustained, ())
        self.assertEqual(runtime.world.states["batch"], "Safe")

    def test_clone_isolates_pending_monitors(self):
        runtime = self._runtime()
        runtime.update_at("batch", "temperature", 9.3, START)
        branch = runtime.clone()
        branch.update_at("batch", "temperature", 5.0, START + timedelta(minutes=1))
        self.assertEqual(branch.pending_count, 0)
        self.assertEqual(runtime.pending_count, 1)


MULTI_SIGNAL = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
region Z crs C = polygon [[0,0],[2,0],[2,2],[0,2],[0,0]]
entity Shipment {
  property position: Point crs C
  property temperature: Decimal unit "Cel"
  state condition oneof [Safe, AtRisk]
}
zone SafeRange over Shipment.temperature = range [2, 8] unit "Cel"
instance batch: Shipment {
  position = point(1, 1)
  temperature = 5.4
  condition = Safe
}
process SustainedExcursion(s: Shipment) {
  when leaves(s.temperature, SafeRange) for 10 min
  changes s.condition: Safe -> AtRisk
}
scenario Excursion {
  assume batch.temperature == 9.3
  run 20 min
  ask coveredBy(batch.temperature, SafeRange)
  ask batch.condition
}
"""


def _compile(source: str):
    from pulse_spatial.compiler import compile_pulse

    return compile_pulse(source, "<test>")


class NumericZoneLanguageTests(unittest.TestCase):
    def test_a_numeric_zone_drives_a_sustained_transition(self):
        model = _compile(MULTI_SIGNAL)
        report = model.run_scenario("Excursion")
        answers = {answer.question: answer.value for answer in report.answers}
        self.assertIs(answers["coveredBy(batch.temperature, SafeRange)"], False)
        self.assertEqual(answers["batch.condition"], "AtRisk")
        kinds = [
            getattr(event, "specification", None) for event in report.result.events
        ]
        self.assertIn("SustainedExcursion@batch", kinds)

    def test_position_and_temperature_coexist_on_one_entity(self):
        model = _compile(MULTI_SIGNAL)
        self.assertEqual(model.world.values[("batch", "temperature")], 5.4)
        self.assertEqual(model.world.positions["batch"].x, 1)
        self.assertEqual(model.world.states["batch"], "Safe")

    def test_zone_rejects_a_non_numeric_member(self):
        from pulse_spatial.compiler import PulseModelError

        source = MULTI_SIGNAL.replace(
            "zone SafeRange over Shipment.temperature = range [2, 8] unit \"Cel\"",
            "zone SafeRange over Shipment.position = range [2, 8]",
        )
        with self.assertRaisesRegex(PulseModelError, "requires a numeric member"):
            _compile(source)

    def test_zone_rejects_a_unit_that_contradicts_the_member(self):
        from pulse_spatial.compiler import PulseModelError

        source = MULTI_SIGNAL.replace('range [2, 8] unit "Cel"', 'range [2, 8] unit "K"')
        with self.assertRaisesRegex(PulseModelError, "declares unit"):
            _compile(source)

    def test_guard_member_must_match_the_zone_member(self):
        from pulse_spatial.compiler import PulseModelError

        source = MULTI_SIGNAL.replace(
            "when leaves(s.temperature, SafeRange)",
            "when leaves(s.position, SafeRange)",
        )
        with self.assertRaisesRegex(PulseModelError, "but zone"):
            _compile(source)


if __name__ == "__main__":
    unittest.main()
