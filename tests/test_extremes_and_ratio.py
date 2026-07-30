"""Windowed extremes, and a derivative with respect to another signal.

Two of the gaps the encoding attempt named. `max` and `min` over a window were
already covered by the design as piecewise constant and simply had not been
built; a derivative per metre rather than per second turned out to need no new
machinery at all, because two rates divide by the same elapsed time and it
cancels.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.compiler import PulseModelError, compile_pulse
from pulse_spatial.derived import DerivationSet, difference, rate_of_change, ratio
from pulse_spatial.model import SpatialWorld
from pulse_spatial.runtime import TemporalSpatialRuntime
from pulse_spatial.windows import WindowedExtreme, WindowError, WindowSet

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)
WINDOW = 600.0


class RatioTests(unittest.TestCase):
    def test_a_ratio_of_two_rates_is_a_derivative_per_unit_of_the_other(self):
        # Rule A10: shale density falling "with depth". Both rates divide by the
        # same elapsed time, so the ratio is change per metre.
        world = SpatialWorld(
            values={("bit", "depth"): 1000.0, ("bit", "density"): 2.40},
            derivations=DerivationSet(
                [
                    rate_of_change("rop", "depth"),
                    rate_of_change("density_rate", "density"),
                    ratio("density_per_metre", "density_rate", "rop"),
                ]
            ),
        )
        world.commit_sample("bit", "depth", 1000.0, START)
        world.commit_sample("bit", "density", 2.40, START)
        world.commit_sample("bit", "depth", 1060.0, START + timedelta(minutes=1))
        world.commit_sample("bit", "density", 2.34, START + timedelta(minutes=1))
        # 60 m in 60 s is 1 m/s; -0.06 in 60 s is -0.001 per second.
        self.assertAlmostEqual(world.values[("bit", "density_per_metre")], -0.001)

    def test_a_zero_denominator_leaves_the_ratio_undefined(self):
        world = SpatialWorld(
            values={("bit", "a"): 1.0, ("bit", "b"): 0.0},
            derivations=DerivationSet([ratio("r", "a", "b")]),
        )
        world.derivations.recompute(world.values, "bit")
        self.assertNotIn(("bit", "r"), world.values)


class ExtremeTests(unittest.TestCase):
    def _runtime(self, greatest: bool = True) -> TemporalSpatialRuntime:
        world = SpatialWorld(
            values={("string", "torque"): 10.0},
            windows=WindowSet(
                extremes=[WindowedExtreme("peak", "torque", WINDOW, greatest)]
            ),
        )
        return TemporalSpatialRuntime(world, START)

    def test_a_maximum_rises_with_a_new_sample(self):
        runtime = self._runtime()
        runtime.update_at("string", "torque", 18.0, START)
        self.assertEqual(runtime.world.values[("string", "peak")], 18.0)
        runtime.update_at("string", "torque", 12.0, START + timedelta(minutes=1))
        # Still 18 -- the peak is what was held, not what is held now.
        self.assertEqual(runtime.world.values[("string", "peak")], 18.0)

    def test_a_maximum_falls_only_when_its_sample_leaves(self):
        runtime = self._runtime()
        runtime.update_at("string", "torque", 18.0, START)
        runtime.update_at("string", "torque", 12.0, START + timedelta(minutes=1))
        # The 18 was in effect until the next sample at +60 s, so it leaves
        # the window at 60 + 600, not at 600.  A held value's stay is measured
        # from when it stopped being held.
        runtime.advance_to(START + timedelta(seconds=WINDOW + 59))
        self.assertEqual(runtime.world.values[("string", "peak")], 18.0)
        runtime.advance_to(START + timedelta(seconds=WINDOW + 61))
        self.assertEqual(runtime.world.values[("string", "peak")], 12.0)

    def test_a_minimum_is_the_same_machinery(self):
        runtime = self._runtime(greatest=False)
        runtime.update_at("string", "torque", 18.0, START)
        runtime.update_at("string", "torque", 12.0, START + timedelta(minutes=1))
        self.assertEqual(runtime.world.values[("string", "peak")], 12.0)

    def test_a_swing_is_a_difference_of_two_extremes(self):
        # Alarm configuration commonly compares maximum against minimum over an
        # interval; that is now writable as one member.
        world = SpatialWorld(
            values={("string", "torque"): 10.0},
            windows=WindowSet(
                extremes=[
                    WindowedExtreme("peak", "torque", WINDOW, True),
                    WindowedExtreme("trough", "torque", WINDOW, False),
                ]
            ),
            derivations=DerivationSet([difference("swing", "peak", "trough")]),
        )
        runtime = TemporalSpatialRuntime(world, START)
        runtime.update_at("string", "torque", 18.0, START)
        runtime.update_at("string", "torque", 12.0, START + timedelta(minutes=1))
        self.assertEqual(runtime.world.values[("string", "swing")], 6.0)

    def test_names_are_unique_across_aggregate_kinds(self):
        with self.assertRaisesRegex(WindowError, "unique"):
            WindowSet(
                extremes=[
                    WindowedExtreme("x", "a", 60.0, True),
                    WindowedExtreme("x", "b", 60.0, False),
                ]
            )


SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity String {
  property position: Point crs C
  property torque: Decimal unit "kNm"
  property depth: Decimal unit "m"
  property density: Decimal unit "sg"
  state condition oneof [Free, Sticking]
}
signal String.peak = max(torque, over 10 min)
signal String.trough = min(torque, over 10 min)
signal String.swing = difference(peak, trough)
signal String.rop = rate(depth)
signal String.density_rate = rate(density)
signal String.density_per_metre = ratio(density_rate, rop)
zone SteadyTorque over String.swing = range [0, 6]
instance s1: String {
  position = point(1, 1) torque = 10 depth = 1000 density = 2.4 condition = Free
}
process Erratic(x: String) {
  when leaves(x.swing, SteadyTorque) for 5 min
  changes x.condition: Free -> Sticking
}
"""


class LanguageTests(unittest.TestCase):
    def test_the_whole_chain_compiles(self):
        compile_pulse(SOURCE, "<test>")

    def test_a_windowed_aggregate_is_undefined_until_a_sample_arrives(self):
        # A window is defined over time and a declaration has no instant, so an
        # instance's initial value does not seed one. A count is the exception:
        # a count of nothing is zero whatever the clock says.
        model = compile_pulse(SOURCE, "<test>")
        self.assertNotIn(("s1", "peak"), model.world.values)
        self.assertNotIn(("s1", "swing"), model.world.values)

    def test_it_becomes_defined_once_sampled(self):
        model = compile_pulse(SOURCE, "<test>")
        runtime = model.temporal_runtime(START)
        runtime.update_at("s1", "torque", 18.0, START)
        self.assertEqual(runtime.world.values[("s1", "peak")], 18.0)
        self.assertEqual(runtime.world.values[("s1", "swing")], 0.0)

    def test_an_extreme_needs_a_window(self):
        source = SOURCE.replace("max(torque, over 10 min)", "max(torque)")
        with self.assertRaisesRegex(PulseModelError, "over"):
            compile_pulse(source, "<test>")

    def test_an_extreme_needs_a_numeric_member(self):
        source = SOURCE.replace("max(torque, over 10 min)", "max(position, over 10 min)")
        with self.assertRaisesRegex(PulseModelError, "rather than numeric"):
            compile_pulse(source, "<test>")


if __name__ == "__main__":
    unittest.main()
