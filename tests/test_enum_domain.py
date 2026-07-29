"""A finite state domain is a zone domain like any other.

Once a state value is just another signal, "the door is open" and "the shipment
is outside the cold zone" are the same construct, and a duration monitor over a
door state needs no new runtime machinery.
"""

import unittest

from pulse_spatial.compiler import PulseModelError, compile_pulse
from pulse_spatial.domains import (
    PREDICATE_COVERED_BY,
    PREDICATE_INSIDE,
    DomainError,
    EnumDomain,
    ValueSet,
    domain_for_value,
    membership,
)

OPEN_STATES = ValueSet(frozenset({"Open"}))

SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
region Z crs C = polygon [[0,0],[2,0],[2,2],[0,2],[0,0]]
entity Container {
  property position: Point crs C
  state door oneof [Closed, Open]
}
zone DoorOpen over Container.door = oneof [Open]
instance box: Container {
  position = point(1, 1)
  door = Closed
}
process SustainedOpening(c: Container) {
  when enters(c.door, DoorOpen) for 5 min
  changes c.door: Open -> Open
}
scenario Opened {
  assume box.door == Open
  run 10 min
  ask coveredBy(box.door, DoorOpen)
}
"""


class EnumMembershipTests(unittest.TestCase):
    def test_membership_is_set_containment(self):
        self.assertTrue(membership("Open", OPEN_STATES, PREDICATE_COVERED_BY))
        self.assertFalse(membership("Closed", OPEN_STATES, PREDICATE_COVERED_BY))

    def test_a_finite_domain_has_no_boundary(self):
        # `inside` and `coveredBy` coincide, unlike the spatial and numeric
        # domains where the boundary separates them.
        for value in ("Open", "Closed"):
            self.assertEqual(
                membership(value, OPEN_STATES, PREDICATE_INSIDE),
                membership(value, OPEN_STATES, PREDICATE_COVERED_BY),
            )

    def test_domain_resolution_prefers_enum_for_strings(self):
        self.assertIsInstance(domain_for_value("Open"), EnumDomain)

    def test_empty_value_sets_are_rejected(self):
        with self.assertRaises(ValueError):
            ValueSet(frozenset())

    def test_a_numeric_value_cannot_use_a_value_set(self):
        with self.assertRaises(DomainError):
            membership(5.0, OPEN_STATES, PREDICATE_COVERED_BY)


class EnumZoneLanguageTests(unittest.TestCase):
    def test_a_state_crossing_drives_a_duration_monitor(self):
        model = compile_pulse(SOURCE, "<test>")
        report = model.run_scenario("Opened")
        answers = {answer.question: answer.value for answer in report.answers}
        self.assertIs(answers["coveredBy(box.door, DoorOpen)"], True)
        specifications = [
            getattr(event, "specification", None) for event in report.result.events
        ]
        self.assertIn("SustainedOpening@box", specifications)

    def test_value_set_must_lie_inside_the_state_domain(self):
        source = SOURCE.replace("oneof [Open]", "oneof [Ajar]")
        with self.assertRaisesRegex(PulseModelError, "outside"):
            compile_pulse(source, "<test>")

    def test_a_value_set_requires_a_state_member(self):
        source = SOURCE.replace(
            "zone DoorOpen over Container.door = oneof [Open]",
            "zone DoorOpen over Container.position = oneof [Open]",
        )
        with self.assertRaisesRegex(PulseModelError, "must be a state member"):
            compile_pulse(source, "<test>")

    def test_scenario_rejects_a_state_value_outside_the_domain(self):
        source = SOURCE.replace("assume box.door == Open", "assume box.door == Ajar")
        with self.assertRaisesRegex(PulseModelError, "must be one of"):
            compile_pulse(source, "<test>")


if __name__ == "__main__":
    unittest.main()
