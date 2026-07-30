"""Guards that read another object through a relation.

Rising torque alone is routine; rising torque while the pump is still
circulating is the stuck-pipe indicator. The pump is a different object, so the
guard has to leave the string and follow a relation. Until relations existed
this could not be written at all.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.compiler import PulseModelError, compile_pulse
from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.domains import Interval, ValueSet
from pulse_spatial.model import STATE_ROLE, Link, SpatialWorld, Zone
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)

SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Pump {
  property rate: Decimal unit "L/min"
  state drive oneof [Running, Stopped]
}
entity DrillString {
  property position: Point crs C
  property torque: Decimal unit "kNm"
  property pump: Pump
  state condition oneof [Free, Sticking]
}
zone NormalTorque over DrillString.torque = range [0, 25] unit "kNm"
zone Circulating over Pump.drive = oneof [Running]
instance mud_pump: Pump { rate = 2000 drive = Running }
instance string_1: DrillString {
  position = point(1, 1) torque = 18 pump = mud_pump condition = Free
}
process DifferentialSticking(s: DrillString) {
  when leaves(s.torque, NormalTorque) and inside(s.pump.drive, Circulating) for 5 min
  changes s.condition: Free -> Sticking
}
scenario Circulating_ { assume string_1.torque == 31 run 10 min ask string_1.condition }
scenario Stopped_ {
  assume mud_pump.drive == Stopped
  assume string_1.torque == 31
  run 10 min ask string_1.condition
}
scenario Cancelled_ {
  assume string_1.torque == 31
  assume mud_pump.drive == Stopped
  run 10 min ask string_1.condition
}
"""


class CrossObjectLanguageTests(unittest.TestCase):
    def _compile(self, source: str = SOURCE):
        return compile_pulse(source, "<test>")

    def test_the_conjunction_needs_both_objects(self):
        model = self._compile()
        self.assertEqual(model.run_scenario("Circulating_").answers[0].value, "Sticking")
        self.assertEqual(model.run_scenario("Stopped_").answers[0].value, "Free")

    def test_the_related_object_changing_cancels_the_monitor(self):
        # Assumptions run at one instant in declaration order: the torque rise
        # starts a monitor and the pump stopping cancels it. The torque never
        # recovers, so only the conjunction can explain the absence of an event.
        model = self._compile()
        report = model.run_scenario("Cancelled_")
        self.assertEqual(report.answers[0].value, "Free")
        # Both signals still cross their own zones, so instantaneous events are
        # expected; what must not appear is a sustained one.
        sustained = [
            event for event in report.result.events if hasattr(event, "specification")
        ]
        self.assertEqual(sustained, [])

    def test_a_path_step_must_be_a_relation(self):
        source = SOURCE.replace("s.pump.drive", "s.torque.drive")
        with self.assertRaisesRegex(PulseModelError, "not a relation"):
            self._compile(source)

    def test_the_zone_must_belong_to_the_entity_the_path_reaches(self):
        source = SOURCE.replace(
            "inside(s.pump.drive, Circulating)", "inside(s.pump.drive, NormalTorque)"
        )
        with self.assertRaisesRegex(PulseModelError, "declared over"):
            self._compile(source)


class CrossObjectRuntimeTests(unittest.TestCase):
    """The same contract exercised directly, sample by sample."""

    def _runtime(self) -> TemporalSpatialRuntime:
        world = SpatialWorld(
            zones={
                "NormalTorque": Zone("NormalTorque", Interval(0.0, 25.0), member="torque"),
                "Circulating": Zone(
                    "Circulating", ValueSet(frozenset({"Running"})), member="drive"
                ),
            },
            values={
                ("pump", "drive"): "Running",
                ("string", "torque"): 18.0,
                ("string", "pump"): Link("pump"),
                ("string", "condition"): "Free",
            },
            roles={
                ("string", STATE_ROLE): "condition",
                ("pump", STATE_ROLE): "drive",
            },
        )
        rule = GeofenceRule(
            name="Sticking",
            kind=EventKind.LEAVES,
            subject="string",
            region="NormalTorque",
            from_state="Free",
            to_state="Sticking",
            minimum_duration_seconds=300.0,
            condition=Condition(
                (
                    Atom("torque", "NormalTorque", "coveredBy", negated=True),
                    Atom("drive", "Circulating", "coveredBy", path=("pump",)),
                )
            ),
        )
        return TemporalSpatialRuntime(world, START, rules=(rule,))

    def test_sampling_the_related_object_can_start_the_monitor(self):
        # The rule's subject is the string, but this sample is of the pump.
        # A runtime that only considered a rule for its own subject's samples
        # would never notice.
        runtime = self._runtime()
        runtime.update_at("string", "torque", 31.0, START)
        self.assertEqual(runtime.pending_count, 1)

        runtime = self._runtime()
        runtime.update_at("pump", "drive", "Stopped", START)
        runtime.update_at("string", "torque", 31.0, START + timedelta(minutes=1))
        self.assertEqual(runtime.pending_count, 0)

    def test_sampling_the_related_object_can_cancel_the_monitor(self):
        runtime = self._runtime()
        runtime.update_at("string", "torque", 31.0, START)
        self.assertEqual(runtime.pending_count, 1)
        runtime.update_at("pump", "drive", "Stopped", START + timedelta(minutes=1))
        self.assertEqual(runtime.pending_count, 0)
        step = runtime.update_at(
            "string", "torque", 32.0, START + timedelta(minutes=20)
        )
        self.assertEqual(step.sustained, ())
        self.assertEqual(runtime.world.states["string"], "Free")

    def test_a_broken_link_makes_the_atom_false(self):
        runtime = self._runtime()
        runtime.world.values[("string", "pump")] = Link("absent")
        runtime.update_at("string", "torque", 31.0, START)
        self.assertEqual(runtime.pending_count, 0)

    def test_the_condition_reports_the_slots_it_reads(self):
        condition = Condition(
            (
                Atom("torque", "NormalTorque", "coveredBy", negated=True),
                Atom("drive", "Circulating", "coveredBy", path=("pump",)),
            )
        )
        world = self._runtime().world
        self.assertEqual(
            condition.reads(world, "string"),
            frozenset({("string", "torque"), ("pump", "drive")}),
        )

    def test_a_path_free_condition_reads_only_its_own_subject(self):
        condition = Condition((Atom("torque", "NormalTorque", "coveredBy"),))
        world = self._runtime().world
        self.assertEqual(condition.reads(world, "string"), frozenset({("string", "torque")}))


if __name__ == "__main__":
    unittest.main()
