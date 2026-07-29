"""Arrival order must not change the result.

The runtime's determinism is defined over event order. These tests check that
putting a bounded reorder buffer in front of it makes arrival order irrelevant,
by running every permutation of a fixed stream rather than a few hand-picked
ones, and by comparing against feeding the same samples to the runtime directly
in event order.
"""

import itertools
import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.domains import Interval
from pulse_spatial.geometry import Point, Polygon
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime
from pulse_spatial.streaming import (
    LatePolicy,
    LateSampleError,
    Sample,
    StreamConflictError,
    StreamingRuntime,
)

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)
SAFE = Interval(2.0, 8.0)

BREACH = Condition(
    (
        Atom("temperature", "SafeRange", "coveredBy", negated=True),
        Atom("humidity", "DryRange", "coveredBy", negated=True),
    )
)


def _world() -> SpatialWorld:
    return SpatialWorld(
        zones={
            "SafeRange": Zone("SafeRange", SAFE, member="temperature"),
            "DryRange": Zone("DryRange", SAFE, member="humidity"),
        },
        values={
            ("batch", "temperature"): 5.0,
            ("batch", "humidity"): 5.0,
            ("batch", "condition"): "Safe",
        },
        roles={("batch", STATE_ROLE): "condition"},
    )


def _runtime() -> TemporalSpatialRuntime:
    rule = GeofenceRule(
        name="Breach",
        kind=EventKind.LEAVES,
        subject="batch",
        region="SafeRange",
        from_state="Safe",
        to_state="AtRisk",
        minimum_duration_seconds=120.0,
        condition=BREACH,
    )
    return TemporalSpatialRuntime(_world(), START, rules=(rule,))


#: Five samples spanning four minutes across two signals.
STREAM = (
    Sample("batch", "temperature", 9.3, START + timedelta(minutes=1)),
    Sample("batch", "humidity", 9.1, START + timedelta(minutes=2)),
    Sample("batch", "temperature", 9.4, START + timedelta(minutes=3)),
    Sample("batch", "humidity", 5.0, START + timedelta(minutes=4)),
    Sample("batch", "temperature", 5.0, START + timedelta(minutes=5)),
)


def _render(steps) -> list[tuple]:
    rendered = []
    for step in steps:
        for event in step.sustained:
            rendered.append(
                (
                    "sustained",
                    event.specification,
                    int((event.started_at - START).total_seconds()),
                    int((event.effective_at - START).total_seconds()),
                    int((event.emitted_at - START).total_seconds()),
                )
            )
        for event in step.instantaneous:
            rendered.append((event.kind.value, event.subject, event.region))
    return rendered


def _outcome_spatial(steps, runtime) -> tuple:
    return (
        tuple(_render(steps)),
        runtime.world.states["asset"],
        runtime.pending_count,
        runtime.world.positions["asset"],
    )


def _outcome(steps, runtime) -> tuple:
    return (
        tuple(_render(steps)),
        runtime.world.states["batch"],
        runtime.pending_count,
        runtime.world.values[("batch", "temperature")],
        runtime.world.values[("batch", "humidity")],
    )


def _run_stream(order, lateness: float, policy=LatePolicy.DROP):
    runtime = _runtime()
    stream = StreamingRuntime(runtime, lateness, policy)
    steps = []
    for sample in order:
        steps.extend(stream.offer(sample))
    steps.extend(stream.flush())
    return steps, runtime, stream


class ArrivalOrderIndependenceTests(unittest.TestCase):
    def test_every_arrival_permutation_agrees(self):
        # The lateness bound covers the whole span, so no permutation can push
        # a sample behind the watermark and every one is directly comparable.
        span = 4 * 60.0
        baseline = None
        for order in itertools.permutations(STREAM):
            steps, runtime, stream = _run_stream(order, span)
            self.assertEqual(stream.stats.dropped_late, 0)
            self.assertEqual(stream.stats.released, len(STREAM))
            outcome = _outcome(steps, runtime)
            if baseline is None:
                baseline = outcome
            else:
                self.assertEqual(outcome, baseline)
        self.assertIsNotNone(baseline)

    def test_streaming_matches_feeding_the_runtime_in_event_order(self):
        direct_runtime = _runtime()
        direct_steps = [
            direct_runtime.update_at(
                sample.subject, sample.member, sample.value, sample.observed_at
            )
            for sample in sorted(STREAM, key=lambda item: item.order_key)
        ]
        direct = _outcome(direct_steps, direct_runtime)

        for order in itertools.permutations(STREAM):
            steps, runtime, _ = _run_stream(order, 4 * 60.0)
            self.assertEqual(_outcome(steps, runtime), direct)

    def test_the_stream_is_not_trivially_buffered_until_flush(self):
        # Order independence would be vacuous if nothing were ever released
        # before the final flush.
        released_early = False
        for order in itertools.permutations(STREAM):
            runtime = _runtime()
            stream = StreamingRuntime(runtime, 4 * 60.0, LatePolicy.DROP)
            for sample in order:
                if stream.offer(sample):
                    released_early = True
            stream.flush()
        self.assertTrue(released_early)

    def test_the_stream_actually_produces_a_sustained_event(self):
        steps, runtime, _ = _run_stream(STREAM, 4 * 60.0)
        rendered = _render(steps)
        self.assertTrue(any(item[0] == "sustained" for item in rendered))
        self.assertEqual(runtime.world.states["batch"], "AtRisk")


class WatermarkTests(unittest.TestCase):
    def test_the_watermark_is_unknown_until_the_first_sample(self):
        stream = StreamingRuntime(_runtime(), 60.0)
        self.assertIsNone(stream.watermark)
        stream.offer(STREAM[0])
        self.assertEqual(stream.watermark, START + timedelta(seconds=0))

    def test_a_sample_behind_the_watermark_is_rejected(self):
        stream = StreamingRuntime(_runtime(), 30.0, LatePolicy.REJECT)
        stream.offer(Sample("batch", "temperature", 9.3, START + timedelta(minutes=5)))
        with self.assertRaisesRegex(LateSampleError, "behind the watermark"):
            stream.offer(
                Sample("batch", "temperature", 9.4, START + timedelta(minutes=1))
            )

    def test_a_sample_behind_the_watermark_can_be_dropped_and_counted(self):
        stream = StreamingRuntime(_runtime(), 30.0, LatePolicy.DROP)
        stream.offer(Sample("batch", "temperature", 9.3, START + timedelta(minutes=5)))
        stream.offer(Sample("batch", "temperature", 9.4, START + timedelta(minutes=1)))
        self.assertEqual(stream.stats.dropped_late, 1)
        self.assertEqual(stream.stats.offered, 2)

    def test_reordering_inside_the_bound_is_accepted(self):
        stream = StreamingRuntime(_runtime(), 120.0, LatePolicy.REJECT)
        stream.offer(Sample("batch", "temperature", 9.3, START + timedelta(minutes=2)))
        # One minute out of order, well inside the two-minute bound.
        stream.offer(Sample("batch", "humidity", 9.1, START + timedelta(minutes=1)))
        stream.flush()
        self.assertEqual(stream.stats.dropped_late, 0)
        self.assertEqual(stream.stats.released, 2)

    def test_negative_lateness_is_refused(self):
        with self.assertRaises(ValueError):
            StreamingRuntime(_runtime(), -1.0)

    def test_a_naive_timestamp_is_refused(self):
        with self.assertRaisesRegex(ValueError, "UTC offset"):
            Sample("batch", "temperature", 9.3, datetime(2026, 7, 30, 8, 0))


class OutOfOrderGpsTests(unittest.TestCase):
    """The motivating case: a position feed that arrives shuffled."""

    ZONE = Polygon.from_xy([(0, 0), (10, 0), (10, 10), (0, 10)])
    TRACK = (
        Sample("asset", "position", Point(5, 5), START + timedelta(minutes=1)),
        Sample("asset", "position", Point(50, 50), START + timedelta(minutes=2)),
        Sample("asset", "position", Point(60, 60), START + timedelta(minutes=3)),
        Sample("asset", "position", Point(5, 5), START + timedelta(minutes=4)),
    )

    def _spatial_runtime(self) -> TemporalSpatialRuntime:
        world = SpatialWorld(
            regions={"Zone": self.ZONE},
            positions={"asset": Point(5, 5)},
            states={"asset": "Safe"},
        )
        rule = GeofenceRule(
            name="Departure",
            kind=EventKind.LEAVES,
            subject="asset",
            region="Zone",
            from_state="Safe",
            to_state="AtRisk",
            minimum_duration_seconds=60.0,
        )
        return TemporalSpatialRuntime(world, START, rules=(rule,))

    def test_shuffled_gps_arrivals_agree_with_ordered_delivery(self):
        ordered = self._spatial_runtime()
        ordered_steps = [
            ordered.update_at(s.subject, s.member, s.value, s.observed_at)
            for s in sorted(self.TRACK, key=lambda item: item.order_key)
        ]
        expected = _outcome_spatial(ordered_steps, ordered)

        for order in itertools.permutations(self.TRACK):
            runtime = self._spatial_runtime()
            stream = StreamingRuntime(runtime, 3 * 60.0, LatePolicy.REJECT)
            steps = []
            for sample in order:
                steps.extend(stream.offer(sample))
            steps.extend(stream.flush())
            self.assertEqual(_outcome_spatial(steps, runtime), expected)

    def test_the_gps_case_is_not_degenerate(self):
        runtime = self._spatial_runtime()
        stream = StreamingRuntime(runtime, 3 * 60.0, LatePolicy.REJECT)
        steps = list(stream.offer(*self.TRACK)) + list(stream.flush())
        rendered = _render(steps)
        self.assertIn("leaves", [item[0] for item in rendered])
        self.assertIn("enters", [item[0] for item in rendered])
        self.assertTrue(any(item[0] == "sustained" for item in rendered))


class ConflictTests(unittest.TestCase):
    def test_two_samples_for_one_member_at_one_instant_conflict(self):
        stream = StreamingRuntime(_runtime(), 0.0, LatePolicy.REJECT)
        moment = START + timedelta(minutes=1)
        stream.offer(Sample("batch", "temperature", 9.3, moment))
        with self.assertRaisesRegex(StreamConflictError, "two samples"):
            stream.offer(Sample("batch", "temperature", 9.4, moment))

    def test_different_members_may_share_an_instant(self):
        stream = StreamingRuntime(_runtime(), 0.0, LatePolicy.REJECT)
        moment = START + timedelta(minutes=1)
        stream.offer(Sample("batch", "temperature", 9.3, moment))
        stream.offer(Sample("batch", "humidity", 9.1, moment))
        stream.flush()
        self.assertEqual(stream.stats.released, 2)


if __name__ == "__main__":
    unittest.main()
