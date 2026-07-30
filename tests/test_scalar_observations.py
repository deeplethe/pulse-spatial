"""Evidence about any member, not only about position.

PULSE v0.1 observed any feature. The current language had narrowed `observe` to
Point properties, which quietly reduced the four-role contract to a contract
about position: nothing else could carry evidence at all. These tests pin the
restored scope and the boundaries kept deliberately.
"""

import unittest

from pulse_spatial.compiler import PulseModelError, compile_pulse
from pulse_spatial.projection import project_data_graph

SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Shipment {
  property position: Point crs C
  property temperature: Decimal unit "Cel"
  state condition oneof [Safe, AtRisk]
}
signal Shipment.drift = rate(temperature)
instance batch: Shipment {
  position = point(1, 1)
  temperature = 5.4
  condition = Safe
}
observe batch.temperature = 9.3 {
  at "2026-07-30T08:00:00Z"
  source probe
  confidence 0.95
}
"""


class ScalarObservationTests(unittest.TestCase):
    def _compile(self, source: str = SOURCE):
        return compile_pulse(source, "<test>")

    def test_a_scalar_member_can_carry_evidence(self):
        model = self._compile()
        observation = model.world.observations[0]
        self.assertEqual(observation.property_name, "temperature")
        self.assertEqual(observation.value, 9.3)
        self.assertEqual(observation.confidence, 0.95)

    def test_evidence_does_not_become_the_asserted_value(self):
        # The whole point of the observed role: recording does not accept.
        model = self._compile()
        self.assertEqual(model.world.values[("batch", "temperature")], 5.4)

    def test_a_position_still_requires_a_point(self):
        source = SOURCE.replace("observe batch.temperature = 9.3", "observe batch.position = 9.3")
        with self.assertRaisesRegex(PulseModelError, "requires a Point"):
            self._compile(source)

    def test_a_scalar_observation_does_not_accept_geometry(self):
        source = SOURCE.replace(
            "observe batch.temperature = 9.3", "observe batch.temperature = point(1, 1)"
        )
        with self.assertRaisesRegex(PulseModelError, "does not accept geometry"):
            self._compile(source)

    def test_the_value_must_match_the_declared_type(self):
        source = SOURCE.replace("observe batch.temperature = 9.3", 'observe batch.temperature = "hot"')
        with self.assertRaisesRegex(PulseModelError, "must have type"):
            self._compile(source)

    def test_accuracy_in_metres_is_refused_for_a_scalar(self):
        source = SOURCE.replace(
            "confidence 0.95", "confidence 0.95\n  accuracy 5 m"
        )
        with self.assertRaisesRegex(PulseModelError, "expressed in metres"):
            self._compile(source)

    def test_a_signal_carries_no_evidence(self):
        source = SOURCE.replace("observe batch.temperature", "observe batch.drift")
        with self.assertRaisesRegex(PulseModelError, "is a signal"):
            self._compile(source)

    def test_a_scalar_result_projects_as_a_literal(self):
        graph = project_data_graph(self._compile().world)
        self.assertIn("a sosa:Result ;", graph)
        self.assertIn('pulse:value "9.3"^^xsd:decimal', graph)
        self.assertIn("pulse:modality pulse:Observed", graph)
        self.assertNotIn("geo:asWKT", graph.split("observation/0001")[1])

    def test_the_projected_graph_parses(self):
        try:
            from rdflib import Graph
        except ImportError:  # pragma: no cover - optional dependency
            self.skipTest("rdflib is not installed")
        graph = project_data_graph(self._compile().world)
        self.assertGreater(len(Graph().parse(data=graph, format="turtle")), 0)


class RelationEvidenceTests(unittest.TestCase):
    def test_a_relation_carries_no_evidence(self):
        source = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Well { property name: String state condition oneof [A, B] }
entity Bore {
  property position: Point crs C
  property parent: Well
  state phase oneof [Open, Cased]
}
instance w: Well { name = "x" condition = A }
instance b: Bore { position = point(1,1) parent = w phase = Open }
observe b.parent = w { at "2026-07-30T08:00:00Z" source log }
"""
        with self.assertRaisesRegex(PulseModelError, "is a relation"):
            compile_pulse(source, "<test>")


if __name__ == "__main__":
    unittest.main()
