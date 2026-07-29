"""Non-spatial zones and signals must reach the data graph.

Positions project as GeoSPARQL geometry and states as `pulse:state`.  Anything
else was previously validated and then dropped, which left the projected view
claiming less than the authoritative model asserts.
"""

import unittest

from pulse_spatial.compiler import compile_pulse
from pulse_spatial.projection import project_data_graph

SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
region Z crs C = polygon [[0,0],[2,0],[2,2],[0,2],[0,0]]
entity Shipment {
  property position: Point crs C
  property temperature: Decimal unit "Cel"
  state condition oneof [Safe, AtRisk]
}
zone SafeRange over Shipment.temperature = range [2, 8] unit "Cel"
zone Risky over Shipment.condition = oneof [AtRisk]
instance batch: Shipment {
  position = point(1, 1)
  temperature = 5.4
  condition = Safe
}
"""


class DomainProjectionTests(unittest.TestCase):
    def setUp(self):
        self.graph = project_data_graph(compile_pulse(SOURCE, "<test>").world)

    def test_a_numeric_zone_projects_its_bounds_and_unit(self):
        self.assertIn("zone/SafeRange> a pulse:Zone", self.graph)
        self.assertIn('pulse:domain "numeric"', self.graph)
        self.assertIn('pulse:observesMember "temperature"', self.graph)
        self.assertIn('pulse:minimum "2"^^xsd:decimal', self.graph)
        self.assertIn('pulse:maximum "8"^^xsd:decimal', self.graph)
        self.assertIn('pulse:unit "Cel"', self.graph)

    def test_an_enum_zone_projects_its_admissible_values(self):
        self.assertIn("zone/Risky> a pulse:Zone", self.graph)
        self.assertIn('pulse:domain "enum"', self.graph)
        self.assertIn('pulse:admissibleValue "AtRisk"', self.graph)

    def test_a_scalar_signal_is_asserted_rather_than_dropped(self):
        self.assertIn("signal/batch.temperature> a pulse:Signal", self.graph)
        self.assertIn('pulse:value "5.4"^^xsd:decimal', self.graph)
        self.assertIn("pulse:modality pulse:Asserted", self.graph)

    def test_role_members_keep_their_standard_projection(self):
        # The position stays GeoSPARQL geometry and the state stays
        # pulse:state; neither is duplicated as a generic signal.
        self.assertIn("geo:asWKT", self.graph)
        self.assertIn('pulse:state "Safe"', self.graph)
        self.assertNotIn("signal/batch.position", self.graph)
        self.assertNotIn("signal/batch.condition", self.graph)

    def test_a_spatial_region_is_not_projected_as_a_pulse_zone(self):
        self.assertNotIn("zone/Z>", self.graph)

    def test_the_graph_parses(self):
        try:
            from rdflib import Graph
        except ImportError:  # pragma: no cover - optional dependency
            self.skipTest("rdflib is not installed")
        self.assertGreater(len(Graph().parse(data=self.graph, format="turtle")), 0)


if __name__ == "__main__":
    unittest.main()
