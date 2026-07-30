"""Derived members, and the two collected rules that motivated them.

A4 in the rule collection compares two live signals ("return mud flow rate
exceeds mud input rate") and E1 bounds a value by two varying signals (ECD
between pore pressure and fracture gradient). Neither is a membership test
against any fixed region, and both become one once a difference is a member.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.derived import (
    Derivation,
    DerivationError,
    DerivationSet,
    difference,
    rate_of_change,
)
from pulse_spatial.domains import Interval
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)

#: Negative or zero differential flow is normal; positive means returns exceed
#: what is pumped in, which is the kick indicator.
NORMAL_DIFFERENTIAL = Interval(-1000.0, 0.0)


class DerivationSetTests(unittest.TestCase):
    def test_a_cycle_is_refused(self):
        with self.assertRaisesRegex(DerivationError, "cycle"):
            DerivationSet(
                [
                    Derivation("a", ("b",), lambda b: b),
                    Derivation("b", ("a",), lambda a: a),
                ]
            )

    def test_self_reference_is_refused(self):
        with self.assertRaisesRegex(DerivationError, "reads itself"):
            Derivation("a", ("a",), lambda a: a)

    def test_a_temporal_derivation_reads_one_member(self):
        with self.assertRaisesRegex(DerivationError, "exactly one member"):
            Derivation("r", ("a", "b"), lambda a, b, p, e: a, temporal=True)

    def test_inputs_are_evaluated_before_their_readers(self):
        derivations = DerivationSet(
            [
                Derivation("outer", ("inner",), lambda x: x * 10),
                Derivation("inner", ("raw",), lambda x: x + 1),
            ]
        )
        values = {("s", "raw"): 1.0}
        derivations.recompute(values, "s")
        self.assertEqual(values[("s", "inner")], 2.0)
        self.assertEqual(values[("s", "outer")], 20.0)

    def test_the_closure_reaches_transitively(self):
        derivations = DerivationSet(
            [
                Derivation("inner", ("raw",), lambda x: x),
                Derivation("outer", ("inner",), lambda x: x),
            ]
        )
        self.assertEqual(derivations.affects("raw"), frozenset({"raw", "inner", "outer"}))
        self.assertEqual(derivations.affects("inner"), frozenset({"inner", "outer"}))
        self.assertEqual(derivations.affects("unrelated"), frozenset({"unrelated"}))

    def test_a_missing_input_removes_the_derived_member(self):
        derivations = DerivationSet([difference("d", "a", "b")])
        values = {("s", "a"): 1.0}
        derivations.recompute(values, "s")
        self.assertNotIn(("s", "d"), values)


class DifferentialFlowTests(unittest.TestCase):
    """Rule A4: returns exceeding input."""

    def _runtime(self) -> TemporalSpatialRuntime:
        world = SpatialWorld(
            zones={"Normal": Zone("Normal", NORMAL_DIFFERENTIAL, member="differential")},
            values={
                ("well", "flow_out"): 100.0,
                ("well", "flow_in"): 100.0,
                ("well", "condition"): "Normal",
            },
            roles={("well", STATE_ROLE): "condition"},
            derivations=DerivationSet([difference("differential", "flow_out", "flow_in")]),
        )
        world.derivations.recompute(world.values, "well")
        rule = GeofenceRule(
            name="Influx",
            kind=EventKind.LEAVES,
            subject="well",
            region="Normal",
            from_state="Normal",
            to_state="Kick",
            minimum_duration_seconds=120.0,
            condition=Condition(
                (Atom("differential", "Normal", "coveredBy", negated=True),)
            ),
        )
        return TemporalSpatialRuntime(world, START, rules=(rule,))

    def test_returns_exceeding_input_starts_a_monitor(self):
        runtime = self._runtime()
        self.assertEqual(runtime.world.values[("well", "differential")], 0.0)
        runtime.update_at("well", "flow_out", 106.0, START + timedelta(minutes=1))
        self.assertEqual(runtime.world.values[("well", "differential")], 6.0)
        self.assertEqual(runtime.pending_count, 1)

    def test_a_change_in_input_flow_alone_can_trigger_it(self):
        # The condition names only `differential`, but sampling `flow_in`
        # changes it. Without the dependency closure the sample would be
        # skipped and the crossing missed.
        runtime = self._runtime()
        runtime.update_at("well", "flow_in", 94.0, START + timedelta(minutes=1))
        self.assertEqual(runtime.world.values[("well", "differential")], 6.0)
        self.assertEqual(runtime.pending_count, 1)

    def test_returning_to_balance_cancels_it(self):
        runtime = self._runtime()
        runtime.update_at("well", "flow_out", 106.0, START + timedelta(minutes=1))
        runtime.update_at("well", "flow_out", 100.0, START + timedelta(minutes=2))
        self.assertEqual(runtime.pending_count, 0)
        self.assertEqual(runtime.world.states["well"], "Normal")

    def test_a_sustained_influx_changes_state(self):
        runtime = self._runtime()
        runtime.update_at("well", "flow_out", 106.0, START + timedelta(minutes=1))
        step = runtime.update_at("well", "flow_out", 107.0, START + timedelta(minutes=3))
        self.assertEqual(len(step.sustained), 1)
        self.assertEqual(runtime.world.states["well"], "Kick")


class PressureWindowTests(unittest.TestCase):
    """Rule E1: ECD between pore pressure and fracture gradient, both varying."""

    def _world(self) -> SpatialWorld:
        world = SpatialWorld(
            zones={
                "LowMargin": Zone("LowMargin", Interval(0.0, 1e9), member="margin_low"),
                "HighMargin": Zone("HighMargin", Interval(0.0, 1e9), member="margin_high"),
            },
            values={
                ("well", "ecd"): 1.35,
                ("well", "pore"): 1.20,
                ("well", "fracture"): 1.50,
            },
            derivations=DerivationSet(
                [
                    difference("margin_low", "ecd", "pore"),
                    difference("margin_high", "fracture", "ecd"),
                ]
            ),
        )
        world.derivations.recompute(world.values, "well")
        return world

    def _inside(self, world) -> bool:
        condition = Condition(
            (
                Atom("margin_low", "LowMargin", "coveredBy"),
                Atom("margin_high", "HighMargin", "coveredBy"),
            )
        )
        return condition.evaluate(world, "well")

    def test_the_window_holds_when_ecd_is_between_the_bounds(self):
        self.assertTrue(self._inside(self._world()))

    def test_a_deepening_pore_pressure_closes_the_window(self):
        world = self._world()
        # The bounds move, not the value: ECD is unchanged but pore pressure
        # has risen past it.
        world.commit_sample("well", "pore", 1.40)
        self.assertFalse(self._inside(world))

    def test_a_falling_fracture_gradient_closes_the_window(self):
        world = self._world()
        world.commit_sample("well", "fracture", 1.30)
        self.assertFalse(self._inside(world))


class RateOfChangeTests(unittest.TestCase):
    def _world(self) -> SpatialWorld:
        return SpatialWorld(
            values={("bit", "depth"): 1000.0},
            derivations=DerivationSet([rate_of_change("rop", "depth")]),
        )

    def test_a_rate_is_undefined_until_a_second_sample(self):
        world = self._world()
        world.commit_sample("bit", "depth", 1000.0, START)
        self.assertNotIn(("bit", "rop"), world.values)

    def test_the_rate_uses_the_previous_sampled_value_and_interval(self):
        world = self._world()
        world.commit_sample("bit", "depth", 1000.0, START)
        world.commit_sample("bit", "depth", 1060.0, START + timedelta(minutes=1))
        self.assertAlmostEqual(world.values[("bit", "rop")], 1.0)

    def test_two_samples_at_one_instant_leave_the_rate_undefined(self):
        world = self._world()
        world.commit_sample("bit", "depth", 1000.0, START)
        world.commit_sample("bit", "depth", 1060.0, START)
        self.assertNotIn(("bit", "rop"), world.values)

    def test_a_drilling_break_is_expressible(self):
        # Rule A1: "increase in drilling penetration rate". The zone is in
        # metres per second, because that is what `rate_of_change` returns;
        # stating it in metres per minute is the obvious way to get this wrong.
        world = self._world()
        world.zones["Normal"] = Zone("Normal", Interval(0.0, 0.5), member="rop")
        condition = Condition((Atom("rop", "Normal", "coveredBy", negated=True),))

        world.commit_sample("bit", "depth", 1000.0, START)
        world.commit_sample("bit", "depth", 1012.0, START + timedelta(minutes=1))
        self.assertAlmostEqual(world.values[("bit", "rop")], 0.2)
        self.assertFalse(condition.evaluate(world, "bit"))

        world.commit_sample("bit", "depth", 1072.0, START + timedelta(minutes=2))
        self.assertAlmostEqual(world.values[("bit", "rop")], 1.0)
        self.assertTrue(condition.evaluate(world, "bit"))


class CloneTests(unittest.TestCase):
    def test_a_branch_carries_its_own_history(self):
        world = SpatialWorld(
            values={("bit", "depth"): 1000.0},
            derivations=DerivationSet([rate_of_change("rop", "depth")]),
        )
        world.commit_sample("bit", "depth", 1000.0, START)
        branch = world.clone()
        branch.commit_sample("bit", "depth", 1060.0, START + timedelta(minutes=1))
        self.assertIn(("bit", "rop"), branch.values)
        self.assertNotIn(("bit", "rop"), world.values)
        self.assertEqual(world.values[("bit", "depth")], 1000.0)


SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Well {
  property position: Point crs C
  property flow_in: Decimal unit "L/min"
  property flow_out: Decimal unit "L/min"
  state condition oneof [Normal, Influx]
}
signal Well.differential = difference(flow_out, flow_in)
zone Balanced over Well.differential = range [-1000, 0]
instance w: Well {
  position = point(1, 1)
  flow_in = 2000
  flow_out = 2000
  condition = Normal
}
process SustainedInflux(x: Well) {
  when leaves(x.differential, Balanced) for 2 min
  changes x.condition: Normal -> Influx
}
scenario Returns { assume w.flow_out == 2060 run 5 min ask w.condition }
scenario Losses { assume w.flow_in == 1940 run 5 min ask w.condition }
"""


class SignalLanguageTests(unittest.TestCase):
    def _compile(self, source: str = SOURCE):
        from pulse_spatial.compiler import compile_pulse

        return compile_pulse(source, "<test>")

    def test_a_signal_is_settled_before_any_sample(self):
        model = self._compile()
        self.assertEqual(model.world.values[("w", "differential")], 0)

    def test_either_input_can_drive_the_rule(self):
        model = self._compile()
        self.assertEqual(model.run_scenario("Returns").answers[0].value, "Influx")
        self.assertEqual(model.run_scenario("Losses").answers[0].value, "Influx")

    def test_a_signal_may_not_be_assigned_by_an_instance(self):
        from pulse_spatial.compiler import PulseModelError

        source = SOURCE.replace("flow_out = 2000", "flow_out = 2000\n  differential = 0")
        with self.assertRaisesRegex(PulseModelError, "unknown member"):
            self._compile(source)

    def test_a_signal_may_not_be_assumed_by_a_scenario(self):
        from pulse_spatial.compiler import PulseModelError

        source = SOURCE.replace("assume w.flow_out == 2060", "assume w.differential == 60")
        # The member exists, so "unknown member" would be misleading; the error
        # has to say why it cannot be assumed and what to do instead.
        with self.assertRaisesRegex(PulseModelError, "assume those instead"):
            self._compile(source)

    def test_a_signal_may_not_collide_with_a_declared_member(self):
        from pulse_spatial.compiler import PulseModelError

        source = SOURCE.replace(
            "signal Well.differential =", "signal Well.flow_in ="
        )
        with self.assertRaisesRegex(PulseModelError, "collides"):
            self._compile(source)

    def test_an_unknown_function_is_named_in_the_error(self):
        from pulse_spatial.compiler import PulseModelError

        source = SOURCE.replace("difference(flow_out, flow_in)", "median(flow_out, flow_in)")
        with self.assertRaisesRegex(PulseModelError, "known functions are"):
            self._compile(source)

    def test_arity_is_checked(self):
        from pulse_spatial.compiler import PulseModelError

        source = SOURCE.replace("difference(flow_out, flow_in)", "difference(flow_out)")
        with self.assertRaisesRegex(PulseModelError, "takes 2 argument"):
            self._compile(source)

    def test_a_signal_over_a_non_numeric_member_is_refused(self):
        from pulse_spatial.compiler import PulseModelError

        source = SOURCE.replace(
            "difference(flow_out, flow_in)", "difference(position, flow_in)"
        )
        with self.assertRaisesRegex(PulseModelError, "rather than numeric"):
            self._compile(source)

    def test_a_zone_over_a_signal_may_not_claim_a_unit(self):
        from pulse_spatial.compiler import PulseModelError

        source = SOURCE.replace(
            "range [-1000, 0]", 'range [-1000, 0] unit "L/min"'
        )
        with self.assertRaisesRegex(PulseModelError, "carries none"):
            self._compile(source)

    def test_a_signal_may_read_an_earlier_signal(self):
        source = SOURCE.replace(
            "zone Balanced",
            "signal Well.doubled = difference(differential, flow_in)\nzone Balanced",
        )
        model = self._compile(source)
        self.assertIn(("w", "doubled"), model.world.values)


if __name__ == "__main__":
    unittest.main()
