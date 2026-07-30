"""Deadband, and the missed alarm it prevents.

A zone has one boundary, so a value oscillating on it crosses on every sample.
The harm is not noise. A duration-qualified rule starts a monitor on each exit
and cancels it on each return, so a genuine sustained excursion never fires:
the alarm is missed, not merely repeated. Alarm practice sets a deadband to
stop exactly this, and ISA-18.2 treats chattering as the defect it prevents.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.compiler import compile_pulse
from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.domains import PREDICATE_COVERED_BY, Interval, membership
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)

#: Leaving at 8.0, returning only at 7.5.
BANDED = Interval(2.0, 8.0, deadband=0.5)
PLAIN = Interval(2.0, 8.0)

#: A reading sitting on the limit with a tenth of a degree of noise, sampled
#: every minute for twenty minutes.  No single excursion lasts the ten minutes
#: the rule requires, and the run ends inside, so nothing is left pending: the
#: excursion is real and sustained, and without a deadband it is invisible.
CHATTER = [8.1, 7.9] * 10


class IntervalTests(unittest.TestCase):
    def test_a_deadband_cannot_exceed_half_the_width(self):
        with self.assertRaises(ValueError):
            Interval(2.0, 8.0, deadband=4.0)

    def test_a_deadband_cannot_be_negative(self):
        with self.assertRaises(ValueError):
            Interval(2.0, 8.0, deadband=-1.0)

    def test_leaving_uses_the_plain_bounds(self):
        # Coming from inside, the value leaves as soon as it passes 8.0.
        self.assertFalse(membership(8.1, BANDED, PREDICATE_COVERED_BY, previous=True))

    def test_returning_uses_the_tightened_bounds(self):
        # Coming from outside, 7.9 is not yet a return; 7.4 is.
        self.assertFalse(membership(7.9, BANDED, PREDICATE_COVERED_BY, previous=False))
        self.assertTrue(membership(7.4, BANDED, PREDICATE_COVERED_BY, previous=False))

    def test_without_a_deadband_the_bit_ignores_where_it_came_from(self):
        for previous in (True, False, None):
            self.assertTrue(
                membership(7.9, PLAIN, PREDICATE_COVERED_BY, previous=previous)
            )


def _world(zone: Interval) -> SpatialWorld:
    return SpatialWorld(
        zones={"SafeRange": Zone("SafeRange", zone, member="temperature")},
        values={("batch", "temperature"): 5.0, ("batch", "condition"): "Safe"},
        roles={("batch", STATE_ROLE): "condition"},
    )


def _runtime(zone: Interval) -> TemporalSpatialRuntime:
    rule = GeofenceRule(
        name="Excursion",
        kind=EventKind.LEAVES,
        subject="batch",
        region="SafeRange",
        from_state="Safe",
        to_state="AtRisk",
        minimum_duration_seconds=600.0,
        condition=Condition(
            (Atom("temperature", "SafeRange", "coveredBy", negated=True),)
        ),
    )
    return TemporalSpatialRuntime(_world(zone), START, rules=(rule,))


class ChatterTests(unittest.TestCase):
    def _drive(self, runtime: TemporalSpatialRuntime) -> list:
        events = []
        for index, value in enumerate(CHATTER, start=1):
            step = runtime.update_at(
                "batch", "temperature", value, START + timedelta(minutes=index)
            )
            events.extend(step.instantaneous)
        return events

    def test_without_a_deadband_the_reading_chatters(self):
        runtime = _runtime(PLAIN)
        events = self._drive(runtime)
        self.assertGreaterEqual(len(events), 6)

    def test_without_a_deadband_the_sustained_alarm_is_missed(self):
        # The harm the deadband exists to prevent: each return cancels the
        # monitor, so ten minutes above the limit never accumulate.
        runtime = _runtime(PLAIN)
        self._drive(runtime)
        runtime.advance_to(START + timedelta(hours=2))
        self.assertEqual(runtime.world.states["batch"], "Safe")

    def test_a_deadband_absorbs_the_oscillation(self):
        runtime = _runtime(BANDED)
        events = self._drive(runtime)
        # One crossing out, and no return, because nothing reached 7.5.
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].kind, EventKind.LEAVES)

    def test_a_deadband_lets_the_sustained_alarm_fire(self):
        runtime = _runtime(BANDED)
        self._drive(runtime)
        runtime.advance_to(START + timedelta(hours=2))
        self.assertEqual(runtime.world.states["batch"], "AtRisk")

    def test_a_real_recovery_still_returns(self):
        # The deadband must not swallow a genuine return.
        runtime = _runtime(BANDED)
        runtime.update_at("batch", "temperature", 9.0, START)
        self.assertEqual(runtime.pending_count, 1)
        runtime.update_at("batch", "temperature", 7.0, START + timedelta(minutes=1))
        self.assertEqual(runtime.pending_count, 0)

    def test_the_condition_reads_the_same_bit_as_the_runtime(self):
        # A stateful zone must not be evaluated two different ways, or a rule
        # and a question would disagree at the boundary.
        runtime = _runtime(BANDED)
        runtime.update_at("batch", "temperature", 8.1, START)
        runtime.update_at("batch", "temperature", 7.9, START + timedelta(minutes=1))
        condition = Condition((Atom("temperature", "SafeRange", "coveredBy"),))
        self.assertFalse(condition.evaluate(runtime.world, "batch"))


class LanguageTests(unittest.TestCase):
    SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Shipment {
  property position: Point crs C
  property temperature: Decimal unit "Cel"
  state condition oneof [Safe, AtRisk]
}
zone SafeRange over Shipment.temperature = range [2, 8] unit "Cel" deadband 0.5
instance batch: Shipment {
  position = point(1, 1) temperature = 5 condition = Safe
}
"""

    def test_a_deadband_is_declarable(self):
        model = compile_pulse(self.SOURCE, "<test>")
        self.assertEqual(model.world.zones["SafeRange"].spec.deadband, 0.5)

    def test_omitting_it_leaves_the_zone_stateless(self):
        model = compile_pulse(self.SOURCE.replace(" deadband 0.5", ""), "<test>")
        self.assertFalse(model.world.zones["SafeRange"].spec.stateful)


if __name__ == "__main__":
    unittest.main()
