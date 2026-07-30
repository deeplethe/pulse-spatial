"""Time-weighted averages, and crossings solved rather than sampled.

Every occupational exposure limit is a time-weighted average: an ACGIH TLV over
eight hours, a STEL over fifteen minutes. The point of these tests is not that
the mean is computed, but that a threshold crossing is detected at the instant
it happens, with no sample there and no periodic re-evaluation -- which is what
distinguishes this from a hopping window.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.domains import Interval
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime
from pulse_spatial.windows import WindowError, WindowedAverage, WindowSet

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)
#: A short window keeps the arithmetic legible; the shape is the STEL's.
WINDOW = 600.0


def _world(limit: float = 5.0) -> SpatialWorld:
    windows = WindowSet(
        averages=[WindowedAverage("exposure", "h2s", WINDOW)]
    )
    return SpatialWorld(
        zones={
            "WithinLimit": Zone("WithinLimit", Interval(0.0, limit), member="exposure")
        },
        values={("sensor", "h2s"): 0.0, ("sensor", "condition"): "Normal"},
        roles={("sensor", STATE_ROLE): "condition"},
        windows=windows,
    )


class MeanTests(unittest.TestCase):
    def test_the_average_is_undefined_until_the_window_is_covered(self):
        # Reporting an eight-hour average after ten minutes would be a
        # different quantity wearing the same name.
        runtime = TemporalSpatialRuntime(_world(), START)
        runtime.update_at("sensor", "h2s", 10.0, START)
        self.assertNotIn(("sensor", "exposure"), runtime.world.values)

    def test_a_held_value_averages_to_itself(self):
        runtime = TemporalSpatialRuntime(_world(), START)
        runtime.update_at("sensor", "h2s", 12.0, START)
        runtime.advance_to(START + timedelta(seconds=2 * WINDOW))
        self.assertAlmostEqual(runtime.world.values[("sensor", "exposure")], 12.0)

    def test_the_mean_is_time_weighted(self):
        runtime = TemporalSpatialRuntime(_world(), START)
        runtime.update_at("sensor", "h2s", 0.0, START)
        # Half the window at 20, half at 0, so the mean is 10.
        runtime.update_at("sensor", "h2s", 20.0, START + timedelta(seconds=WINDOW))
        runtime.advance_to(START + timedelta(seconds=1.5 * WINDOW))
        self.assertAlmostEqual(runtime.world.values[("sensor", "exposure")], 10.0)


class CrossingTests(unittest.TestCase):
    def _runtime(self, limit: float = 5.0) -> TemporalSpatialRuntime:
        rule = GeofenceRule(
            name="OverExposure",
            kind=EventKind.LEAVES,
            subject="sensor",
            region="WithinLimit",
            from_state="Normal",
            to_state="Exceeded",
            condition=Condition(
                (Atom("exposure", "WithinLimit", "coveredBy", negated=True),)
            ),
        )
        return TemporalSpatialRuntime(_world(limit), START, rules=(rule,))

    def test_the_limit_is_crossed_between_samples(self):
        # h2s is held at 10 from the start of the window. The mean rises
        # linearly and reaches the limit of 5 exactly halfway, at t = 900 s,
        # where no sample exists. A hopping window would report it at the next
        # slide boundary instead.
        runtime = self._runtime(limit=5.0)
        runtime.update_at("sensor", "h2s", 0.0, START)
        runtime.update_at("sensor", "h2s", 10.0, START + timedelta(seconds=WINDOW))

        runtime.advance_to(START + timedelta(seconds=WINDOW + WINDOW / 2 - 1))
        self.assertEqual(runtime.world.states["sensor"], "Normal")

        runtime.advance_to(START + timedelta(seconds=2 * WINDOW))
        self.assertEqual(runtime.world.states["sensor"], "Exceeded")

    def test_the_crossing_instant_is_solved_not_snapped_to_a_step(self):
        runtime = self._runtime(limit=5.0)
        runtime.update_at("sensor", "h2s", 0.0, START)
        runtime.update_at("sensor", "h2s", 10.0, START + timedelta(seconds=WINDOW))
        schedule = runtime._window_schedule(START + timedelta(seconds=2 * WINDOW))
        expected = START + timedelta(seconds=WINDOW + WINDOW / 2)
        self.assertIn(expected, schedule)

    def test_a_single_long_advance_finds_the_same_crossing(self):
        # The schedule is walked inside one advance, so the caller does not have
        # to step time finely to avoid missing a flip.
        runtime = self._runtime(limit=5.0)
        runtime.update_at("sensor", "h2s", 0.0, START)
        runtime.update_at("sensor", "h2s", 10.0, START + timedelta(seconds=WINDOW))
        runtime.advance_to(START + timedelta(days=1))
        self.assertEqual(runtime.world.states["sensor"], "Exceeded")

    def test_a_concentration_below_the_limit_never_trips_it(self):
        runtime = self._runtime(limit=5.0)
        runtime.update_at("sensor", "h2s", 4.0, START)
        runtime.advance_to(START + timedelta(days=1))
        self.assertEqual(runtime.world.states["sensor"], "Normal")
        self.assertAlmostEqual(runtime.world.values[("sensor", "exposure")], 4.0)

    def test_a_brief_spike_stays_under_the_average(self):
        # The reason exposure limits are averages: a short excursion well above
        # the limit does not by itself exceed it.
        runtime = self._runtime(limit=5.0)
        runtime.update_at("sensor", "h2s", 0.0, START)
        runtime.update_at("sensor", "h2s", 40.0, START + timedelta(seconds=WINDOW))
        runtime.update_at("sensor", "h2s", 0.0, START + timedelta(seconds=WINDOW + 30))
        runtime.advance_to(START + timedelta(seconds=3 * WINDOW))
        self.assertEqual(runtime.world.states["sensor"], "Normal")


class ValidationTests(unittest.TestCase):
    def test_a_window_must_be_positive(self):
        with self.assertRaisesRegex(WindowError, "positive window"):
            WindowedAverage("a", "m", 0.0)

    def test_an_average_may_not_average_itself(self):
        with self.assertRaisesRegex(WindowError, "averages itself"):
            WindowedAverage("m", "m", 60.0)

    def test_a_sample_of_the_averaged_member_reaches_the_average(self):
        world = _world()
        self.assertIn("exposure", world.affects("h2s"))
        self.assertNotIn("exposure", world.affects("unrelated"))


if __name__ == "__main__":
    unittest.main()
