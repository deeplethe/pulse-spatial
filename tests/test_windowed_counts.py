"""Counts of crossings inside a moving window.

ANSI/ISA-18.2 defines a chattering alarm by transitions per minute, and a motor
rating limits starts "any time within a moving one hour period". The interesting
property is not that a count rises: it is that it falls with no sample at all,
when an entry ages out, and that a condition over it can therefore flip during
an advance.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.domains import Interval, ValueSet
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime
from pulse_spatial.windows import WindowedCount, WindowError, WindowSet

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)
HOUR = 3600.0


def _world() -> SpatialWorld:
    """A motor whose starts are counted over a sliding hour."""

    windows = WindowSet(
        [
            WindowedCount(
                name="starts",
                member="drive",
                zone="RunningZone",
                entering=True,
                window_seconds=HOUR,
            )
        ]
    )
    world = SpatialWorld(
        zones={
            "RunningZone": Zone(
                "RunningZone", ValueSet(frozenset({"Running"})), member="drive"
            ),
            # More than four starts in the window is the violation.
            "Excessive": Zone("Excessive", Interval(5.0, 1e9), member="starts"),
        },
        values={("motor", "drive"): "Stopped", ("motor", "condition"): "Normal"},
        roles={("motor", STATE_ROLE): "condition"},
        windows=windows,
    )
    world.values.update(windows.initial_values(["motor"]))
    return world


def _cycle(runtime: TemporalSpatialRuntime, at: datetime) -> None:
    """One start and stop, which is one counted crossing."""

    runtime.update_at("motor", "drive", "Running", at)
    runtime.update_at("motor", "drive", "Stopped", at + timedelta(seconds=1))


class WindowedCountTests(unittest.TestCase):
    def test_a_count_starts_at_zero_rather_than_absent(self):
        # Unlike a rate, a count of nothing is a defined quantity, so a zone
        # over it reads correctly before anything has happened.
        world = _world()
        self.assertEqual(world.values[("motor", "starts")], 0)

    def test_crossings_accumulate(self):
        runtime = TemporalSpatialRuntime(_world(), START)
        for index in range(4):
            _cycle(runtime, START + timedelta(minutes=10 * index))
        self.assertEqual(runtime.world.values[("motor", "starts")], 4)

    def test_only_the_counted_direction_is_counted(self):
        runtime = TemporalSpatialRuntime(_world(), START)
        _cycle(runtime, START)
        # The stop is a `leaves` crossing and must not add to a count of entries.
        self.assertEqual(runtime.world.values[("motor", "starts")], 1)

    def test_an_entry_leaves_the_window_with_no_sample(self):
        # The property the design is about: time alone changes the value.
        runtime = TemporalSpatialRuntime(_world(), START)
        _cycle(runtime, START)
        _cycle(runtime, START + timedelta(minutes=30))
        self.assertEqual(runtime.world.values[("motor", "starts")], 2)

        runtime.advance_to(START + timedelta(minutes=61))
        self.assertEqual(runtime.world.values[("motor", "starts")], 1)
        runtime.advance_to(START + timedelta(minutes=91))
        self.assertEqual(runtime.world.values[("motor", "starts")], 0)

    def test_the_window_slides_rather_than_resetting(self):
        # A tumbling window would drop all four at once at the hour boundary.
        runtime = TemporalSpatialRuntime(_world(), START)
        for index in range(4):
            _cycle(runtime, START + timedelta(minutes=15 * index))
        runtime.advance_to(START + timedelta(minutes=50))
        self.assertEqual(runtime.world.values[("motor", "starts")], 4)
        runtime.advance_to(START + timedelta(minutes=61))
        self.assertEqual(runtime.world.values[("motor", "starts")], 3)
        runtime.advance_to(START + timedelta(minutes=76))
        self.assertEqual(runtime.world.values[("motor", "starts")], 2)


class WindowedRuleTests(unittest.TestCase):
    def _runtime(self, duration: float | None = None) -> TemporalSpatialRuntime:
        rule = GeofenceRule(
            name="TooManyStarts",
            kind=EventKind.ENTERS,
            subject="motor",
            region="Excessive",
            from_state="Normal",
            to_state="Overworked",
            minimum_duration_seconds=duration,
            condition=Condition((Atom("starts", "Excessive", "coveredBy"),)),
        )
        return TemporalSpatialRuntime(_world(), START, rules=(rule,))

    def test_the_fifth_start_within_the_hour_trips_the_rule(self):
        runtime = self._runtime()
        for index in range(4):
            _cycle(runtime, START + timedelta(minutes=5 * index))
        self.assertEqual(runtime.world.states["motor"], "Normal")
        _cycle(runtime, START + timedelta(minutes=20))
        self.assertEqual(runtime.world.states["motor"], "Overworked")

    def test_five_starts_spread_beyond_the_hour_do_not(self):
        runtime = self._runtime()
        for index in range(5):
            _cycle(runtime, START + timedelta(minutes=20 * index))
        self.assertEqual(runtime.world.states["motor"], "Normal")
        self.assertLessEqual(runtime.world.values[("motor", "starts")], 4)

    def test_a_monitor_started_by_a_count_is_cancelled_when_it_ages_out(self):
        # The count falls below the threshold with no sample, so the
        # cancellation happens inside an advance.
        runtime = self._runtime(duration=2 * HOUR)
        for index in range(5):
            _cycle(runtime, START + timedelta(minutes=5 * index))
        self.assertEqual(runtime.pending_count, 1)

        runtime.advance_to(START + timedelta(minutes=61))
        self.assertEqual(runtime.world.values[("motor", "starts")], 4)
        self.assertEqual(runtime.pending_count, 0)
        self.assertEqual(runtime.world.states["motor"], "Normal")

    def test_a_sustained_excess_still_fires(self):
        runtime = self._runtime(duration=600.0)
        for index in range(5):
            _cycle(runtime, START + timedelta(minutes=index))
        self.assertEqual(runtime.pending_count, 1)
        emitted = runtime.advance_to(START + timedelta(minutes=20))
        self.assertEqual(len(emitted), 1)
        self.assertEqual(runtime.world.states["motor"], "Overworked")


class WindowValidationTests(unittest.TestCase):
    def test_a_window_must_be_positive(self):
        with self.assertRaisesRegex(WindowError, "positive window"):
            WindowedCount("c", "m", "z", True, 0.0)

    def test_a_count_may_not_count_itself(self):
        with self.assertRaisesRegex(WindowError, "counts itself"):
            WindowedCount("m", "m", "z", True, 60.0)

    def test_names_are_unique(self):
        with self.assertRaisesRegex(WindowError, "unique"):
            WindowSet(
                [
                    WindowedCount("c", "a", "z", True, 60.0),
                    WindowedCount("c", "b", "z", True, 60.0),
                ]
            )

    def test_a_sample_of_the_counted_member_reaches_the_count(self):
        world = _world()
        self.assertIn("starts", world.affects("drive"))
        self.assertNotIn("starts", world.affects("unrelated"))


if __name__ == "__main__":
    unittest.main()
