"""Conjunctive guards across domains, and the joint clock they need.

The interesting cases are not that a conjunction fires. They are that it is
cancelled when *either* signal recovers, and that with signals arriving at
different times the monitor starts when the conjunction becomes true rather
than when either half did.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.compiler import PulseModelError, compile_pulse
from pulse_spatial.conditions import Atom, Condition, crossing_condition
from pulse_spatial.domains import Interval
from pulse_spatial.geometry import Point, Polygon
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime

START = datetime(2026, 7, 19, 8, 0, tzinfo=timezone.utc)
ZONE = Polygon.from_xy([(0, 0), (10, 0), (10, 10), (0, 10)])
INSIDE = Point(5, 5)
OUTSIDE = Point(50, 50)

BREACH = Condition(
    (
        Atom("position", "ColdZone", "coveredBy", negated=True),
        Atom("temperature", "SafeRange", "coveredBy", negated=True),
    )
)


def _runtime(duration: float | None = 600.0) -> TemporalSpatialRuntime:
    world = SpatialWorld(
        zones={
            "ColdZone": Zone("ColdZone", ZONE),
            "SafeRange": Zone("SafeRange", Interval(2.0, 8.0), member="temperature"),
        },
        values={
            ("batch", "position"): INSIDE,
            ("batch", "temperature"): 5.0,
            ("batch", "condition"): "Safe",
        },
        roles={("batch", STATE_ROLE): "condition"},
    )
    rule = GeofenceRule(
        name="ThermalBreach",
        kind=EventKind.LEAVES,
        subject="batch",
        region="ColdZone",
        from_state="Safe",
        to_state="AtRisk",
        minimum_duration_seconds=duration,
        condition=BREACH,
    )
    return TemporalSpatialRuntime(world, START, rules=(rule,))


class ConjunctionTests(unittest.TestCase):
    def test_one_signal_alone_starts_no_monitor(self):
        runtime = _runtime()
        runtime.update_at("batch", "position", OUTSIDE, START)
        self.assertEqual(runtime.pending_count, 0)

        runtime = _runtime()
        runtime.update_at("batch", "temperature", 9.3, START)
        self.assertEqual(runtime.pending_count, 0)

    def test_the_monitor_starts_when_the_conjunction_becomes_true(self):
        runtime = _runtime()
        runtime.update_at("batch", "position", OUTSIDE, START)
        runtime.update_at("batch", "temperature", 9.3, START + timedelta(minutes=3))
        self.assertEqual(runtime.pending_count, 1)

        step = runtime.update_at(
            "batch", "temperature", 9.4, START + timedelta(minutes=13)
        )
        self.assertEqual(len(step.sustained), 1)
        # The deadline runs from the second signal, not the first.
        self.assertEqual(
            step.sustained[0].started_at, START + timedelta(minutes=3)
        )
        self.assertEqual(runtime.world.states["batch"], "AtRisk")

    def test_either_signal_recovering_cancels_the_monitor(self):
        for member, recovered in (("position", INSIDE), ("temperature", 5.0)):
            with self.subTest(member=member):
                runtime = _runtime()
                runtime.update_at("batch", "position", OUTSIDE, START)
                runtime.update_at("batch", "temperature", 9.3, START)
                self.assertEqual(runtime.pending_count, 1)

                runtime.update_at(
                    "batch", member, recovered, START + timedelta(minutes=4)
                )
                self.assertEqual(runtime.pending_count, 0)

                later = runtime.update_at(
                    "batch", "temperature", 5.1, START + timedelta(minutes=30)
                )
                self.assertEqual(later.sustained, ())
                self.assertEqual(runtime.world.states["batch"], "Safe")

    def test_order_of_arrival_does_not_change_the_outcome(self):
        outcomes = []
        for first, second in (
            (("position", OUTSIDE), ("temperature", 9.3)),
            (("temperature", 9.3), ("position", OUTSIDE)),
        ):
            runtime = _runtime()
            runtime.update_at("batch", first[0], first[1], START)
            runtime.update_at("batch", second[0], second[1], START)
            runtime.update_at(
                "batch", "temperature", 9.4, START + timedelta(minutes=10)
            )
            outcomes.append(runtime.world.states["batch"])
        self.assertEqual(outcomes, ["AtRisk", "AtRisk"])

    def test_a_held_signal_still_counts(self):
        # Temperature is sampled once and never again; the conjunction must
        # still see it when the position sample arrives much later.
        runtime = _runtime()
        runtime.update_at("batch", "temperature", 9.3, START)
        runtime.update_at("batch", "position", OUTSIDE, START + timedelta(hours=5))
        self.assertEqual(runtime.pending_count, 1)


class ImmediateConjunctionTests(unittest.TestCase):
    def test_an_undurated_conjunction_applies_at_once(self):
        runtime = _runtime(duration=None)
        runtime.update_at("batch", "position", OUTSIDE, START)
        self.assertEqual(runtime.world.states["batch"], "Safe")
        runtime.update_at("batch", "temperature", 9.3, START + timedelta(minutes=1))
        self.assertEqual(runtime.world.states["batch"], "AtRisk")


class ConditionAlgebraTests(unittest.TestCase):
    def test_a_legacy_crossing_is_a_single_negated_atom(self):
        leaves = crossing_condition("position", "Z", entering=False)
        enters = crossing_condition("position", "Z", entering=True)
        self.assertTrue(leaves.atoms[0].negated)
        self.assertFalse(enters.atoms[0].negated)
        self.assertEqual(leaves.members, frozenset({"position"}))

    def test_an_atom_with_no_value_is_false_even_when_negated(self):
        world = SpatialWorld(zones={"Z": Zone("Z", ZONE)})
        atom = Atom("position", "Z", "coveredBy", negated=True)
        self.assertFalse(atom.evaluate(world, "ghost"))

    def test_a_condition_mentions_every_member_it_reads(self):
        self.assertEqual(BREACH.members, frozenset({"position", "temperature"}))

    def test_an_empty_conjunction_is_rejected(self):
        with self.assertRaises(ValueError):
            Condition(())


COMPOSITE_SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
region Z crs C = polygon [[0,0],[10,0],[10,10],[0,10],[0,0]]
entity Shipment {
  property position: Point crs C
  property temperature: Decimal unit "Cel"
  state condition oneof [Safe, AtRisk]
}
zone SafeRange over Shipment.temperature = range [2, 8] unit "Cel"
instance batch: Shipment {
  position = point(5, 5)
  temperature = 5.4
  condition = Safe
}
process ThermalBreach(s: Shipment) {
  when leaves(s.position, Z) and leaves(s.temperature, SafeRange) for 10 min
  changes s.condition: Safe -> AtRisk
}
scenario Both { assume batch.position == point(50, 50) assume batch.temperature == 9.3 run 20 min ask batch.condition }
scenario OnlyPosition { assume batch.position == point(50, 50) run 20 min ask batch.condition }
"""


class CompositeLanguageTests(unittest.TestCase):
    def test_the_conjunction_discriminates(self):
        model = compile_pulse(COMPOSITE_SOURCE, "<test>")
        both = model.run_scenario("Both").answers[0].value
        only = model.run_scenario("OnlyPosition").answers[0].value
        self.assertEqual(both, "AtRisk")
        self.assertEqual(only, "Safe")

    def test_a_conjunct_must_use_the_process_parameter(self):
        source = COMPOSITE_SOURCE.replace(
            "and leaves(s.temperature, SafeRange)",
            "and leaves(batch.temperature, SafeRange)",
        )
        with self.assertRaisesRegex(PulseModelError, "must use parameter"):
            compile_pulse(source, "<test>")

    def test_a_conjunct_member_must_match_its_zone(self):
        source = COMPOSITE_SOURCE.replace(
            "and leaves(s.temperature, SafeRange)", "and leaves(s.position, SafeRange)"
        )
        with self.assertRaisesRegex(PulseModelError, "but zone"):
            compile_pulse(source, "<test>")

    def test_an_unknown_conjunct_keyword_is_rejected(self):
        source = COMPOSITE_SOURCE.replace(
            "and leaves(s.temperature, SafeRange)",
            "and beyond(s.temperature, SafeRange)",
        )
        with self.assertRaisesRegex(PulseModelError, "unsupported term"):
            compile_pulse(source, "<test>")


if __name__ == "__main__":
    unittest.main()
