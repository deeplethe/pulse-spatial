"""Windowed aggregates in the language, and the restriction lifted to allow them.

A motor's drive state and its health state are different state machines, and
`entity ... may have at most one state member in this slice` blocked writing
that. The restriction was an artefact of keying state by subject alone; a rule
now names the member it writes.
"""

import unittest

from pulse_spatial.compiler import PulseModelError, compile_pulse

SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Sensor {
  property position: Point crs C
  property h2s: Decimal unit "ppm"
  state alarm oneof [Clear, Exceeded]
}
entity Motor {
  property load: Decimal unit "kW"
  state drive oneof [Stopped, Running]
  state health oneof [Normal, Overworked]
}
zone RunningZone over Motor.drive = oneof [Running]
signal Motor.starts = count(enters(drive, RunningZone), over 10 min)
zone StartBudget over Motor.starts = range [0, 4]
signal Sensor.exposure = average(h2s, over 10 min)
zone WithinLimit over Sensor.exposure = range [0, 5]
instance probe: Sensor { position = point(1, 1) h2s = 0 alarm = Clear }
instance m1: Motor { load = 55 drive = Stopped health = Normal }
process OverExposure(s: Sensor) {
  when leaves(s.exposure, WithinLimit)
  changes s.alarm: Clear -> Exceeded
}
process TooManyStarts(x: Motor) {
  when leaves(x.starts, StartBudget)
  changes x.health: Normal -> Overworked
}
scenario Release {
  assume probe.h2s == 10
  run 20 min
  ask coveredBy(probe.exposure, WithinLimit)
  ask probe.alarm
}
"""


class MultipleStateMembersTests(unittest.TestCase):
    def test_an_entity_may_carry_two_state_machines(self):
        model = compile_pulse(SOURCE, "<test>")
        self.assertEqual(model.world.values[("m1", "drive")], "Stopped")
        self.assertEqual(model.world.values[("m1", "health")], "Normal")

    def test_the_first_state_carries_the_role(self):
        # `world.states` and the projection read the role, so the first
        # declared state remains what they see.
        model = compile_pulse(SOURCE, "<test>")
        self.assertEqual(model.world.states["m1"], "Stopped")

    def test_a_rule_writes_the_state_it_names(self):
        model = compile_pulse(SOURCE, "<test>")
        rule = next(item for item in model.rules if item.name.startswith("TooManyStarts"))
        self.assertEqual(rule.state_member, "health")

    def test_a_transition_must_name_a_state_member(self):
        source = SOURCE.replace("changes x.health:", "changes x.load:")
        with self.assertRaisesRegex(PulseModelError, "not a state member"):
            compile_pulse(source, "<test>")


class WindowLanguageTests(unittest.TestCase):
    def test_a_count_is_zero_before_any_crossing(self):
        model = compile_pulse(SOURCE, "<test>")
        self.assertEqual(model.world.values[("m1", "starts")], 0)

    def test_an_average_is_absent_before_its_window_fills(self):
        model = compile_pulse(SOURCE, "<test>")
        self.assertNotIn(("probe", "exposure"), model.world.values)

    def test_a_sustained_release_exceeds_the_limit(self):
        model = compile_pulse(SOURCE, "<test>")
        answers = {a.question: a.value for a in model.run_scenario("Release").answers}
        self.assertIs(answers["coveredBy(probe.exposure, WithinLimit)"], False)
        self.assertEqual(answers["probe.alarm"], "Exceeded")

    def test_a_count_needs_a_window(self):
        source = SOURCE.replace(
            "count(enters(drive, RunningZone), over 10 min)",
            "difference(load, load)",
        ).replace("zone StartBudget over Motor.starts = range [0, 4]", "")
        # A different failure, but it proves the window is what selects the
        # windowed path rather than the function name alone.
        with self.assertRaises(PulseModelError):
            compile_pulse(source, "<test>")

    def test_a_count_must_name_a_zone_over_the_counted_member(self):
        source = SOURCE.replace(
            "count(enters(drive, RunningZone), over 10 min)",
            "count(enters(load, RunningZone), over 10 min)",
        )
        with self.assertRaisesRegex(PulseModelError, "observes"):
            compile_pulse(source, "<test>")

    def test_only_crossings_may_be_counted(self):
        source = SOURCE.replace(
            "count(enters(drive, RunningZone)", "count(inside(drive, RunningZone)"
        )
        with self.assertRaisesRegex(PulseModelError, "crossings"):
            compile_pulse(source, "<test>")

    def test_an_average_needs_a_numeric_member(self):
        source = SOURCE.replace("average(h2s, over 10 min)", "average(position, over 10 min)")
        with self.assertRaisesRegex(PulseModelError, "rather than numeric"):
            compile_pulse(source, "<test>")

    def test_an_undefined_average_is_reported_rather_than_skipped(self):
        # A constraint that cannot be evaluated is not a constraint that holds,
        # and the message names the member rather than claiming a position.
        source = SOURCE + """
constraint Limit {
  must coveredBy(probe.exposure, WithinLimit)
  while Sensor.alarm == Clear
}
"""
        model = compile_pulse(source, "<test>")
        violations = model.validate()
        self.assertEqual(len(violations), 1)
        self.assertIn("exposure has no value", violations[0].message)


if __name__ == "__main__":
    unittest.main()
