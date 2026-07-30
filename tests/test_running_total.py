"""Accumulation, and a threshold met between samples.

Rule B1 compares accumulated hole fill against expected displacement. That is an
integral with no window: it never forgets, which makes it simpler than a windowed
aggregate rather than harder. Between samples the held value is constant, so the
total is a straight line and the crossing is one division.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.compiler import PulseModelError, compile_pulse
from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.domains import Interval
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime
from pulse_spatial.windows import RunningTotal, WindowError, WindowSet

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)


def _world(limit: float = 600.0) -> SpatialWorld:
    return SpatialWorld(
        zones={"WithinBudget": Zone("WithinBudget", Interval(0.0, limit), member="filled")},
        values={("well", "fill_rate"): 0.0, ("well", "condition"): "Normal"},
        roles={("well", STATE_ROLE): "condition"},
        windows=WindowSet(totals=[RunningTotal("filled", "fill_rate")]),
    )


class AccumulationTests(unittest.TestCase):
    def test_a_total_starts_at_zero_when_first_sampled(self):
        runtime = TemporalSpatialRuntime(_world(), START)
        runtime.update_at("well", "fill_rate", 2.0, START)
        self.assertEqual(runtime.world.values[("well", "filled")], 0.0)

    def test_a_held_rate_accumulates_over_time(self):
        runtime = TemporalSpatialRuntime(_world(), START)
        runtime.update_at("well", "fill_rate", 2.0, START)
        runtime.advance_to(START + timedelta(seconds=100))
        self.assertAlmostEqual(runtime.world.values[("well", "filled")], 200.0)

    def test_the_interval_is_credited_to_the_value_held_during_it(self):
        # The rate changes at t=100; the first hundred seconds belong to the
        # old rate, not the new one.
        runtime = TemporalSpatialRuntime(_world(), START)
        runtime.update_at("well", "fill_rate", 2.0, START)
        runtime.update_at("well", "fill_rate", 5.0, START + timedelta(seconds=100))
        self.assertAlmostEqual(runtime.world.values[("well", "filled")], 200.0)
        runtime.advance_to(START + timedelta(seconds=200))
        self.assertAlmostEqual(runtime.world.values[("well", "filled")], 700.0)

    def test_a_total_never_forgets(self):
        runtime = TemporalSpatialRuntime(_world(), START)
        runtime.update_at("well", "fill_rate", 1.0, START)
        runtime.advance_to(START + timedelta(hours=2))
        runtime.update_at("well", "fill_rate", 0.0, START + timedelta(hours=2))
        runtime.advance_to(START + timedelta(hours=4))
        # Two hours at one per second, and nothing given back.
        self.assertAlmostEqual(runtime.world.values[("well", "filled")], 7200.0)


class CrossingTests(unittest.TestCase):
    def _runtime(self, limit: float = 600.0) -> TemporalSpatialRuntime:
        rule = GeofenceRule(
            name="OverFill",
            kind=EventKind.LEAVES,
            subject="well",
            region="WithinBudget",
            from_state="Normal",
            to_state="Excess",
            condition=Condition(
                (Atom("filled", "WithinBudget", "coveredBy", negated=True),)
            ),
        )
        return TemporalSpatialRuntime(_world(limit), START, rules=(rule,))

    def test_the_budget_is_crossed_between_samples(self):
        # Two per second against a budget of 600 is met at t=300, where no
        # sample exists.
        runtime = self._runtime(limit=600.0)
        runtime.update_at("well", "fill_rate", 2.0, START)

        runtime.advance_to(START + timedelta(seconds=299))
        self.assertEqual(runtime.world.states["well"], "Normal")

        runtime.advance_to(START + timedelta(seconds=400))
        self.assertEqual(runtime.world.states["well"], "Excess")

    def test_the_crossing_instant_is_solved(self):
        runtime = self._runtime(limit=600.0)
        runtime.update_at("well", "fill_rate", 2.0, START)
        schedule = runtime._window_schedule(START + timedelta(seconds=400))
        self.assertIn(START + timedelta(seconds=300), schedule)

    def test_a_zero_rate_schedules_nothing(self):
        runtime = self._runtime()
        runtime.update_at("well", "fill_rate", 0.0, START)
        self.assertEqual(runtime._window_schedule(START + timedelta(days=1)), ())


class ValidationTests(unittest.TestCase):
    def test_a_total_may_not_total_itself(self):
        with self.assertRaisesRegex(WindowError, "totals itself"):
            RunningTotal("x", "x")

    def test_a_total_refuses_a_window(self):
        source = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Well {
  property position: Point crs C
  property fill_rate: Decimal unit "L/s"
  state condition oneof [Normal, Excess]
}
signal Well.filled = total(fill_rate, over 10 min)
instance w: Well { position = point(1,1) fill_rate = 0 condition = Normal }
"""
        with self.assertRaisesRegex(PulseModelError, "without a window"):
            compile_pulse(source, "<test>")

    def test_the_language_surface_compiles(self):
        source = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Well {
  property position: Point crs C
  property fill_rate: Decimal unit "L/s"
  property expected: Decimal unit "L"
  state condition oneof [Normal, Excess]
}
signal Well.filled = total(fill_rate)
signal Well.shortfall = difference(expected, filled)
zone Acceptable over Well.shortfall = range [-50, 50]
instance w: Well {
  position = point(1,1) fill_rate = 0 expected = 100 condition = Normal
}
process ImproperFill(x: Well) {
  when leaves(x.shortfall, Acceptable) for 5 min
  changes x.condition: Normal -> Excess
}
"""
        model = compile_pulse(source, "<test>")
        self.assertEqual(len(model.rules), 1)


if __name__ == "__main__":
    unittest.main()
