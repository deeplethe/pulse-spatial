"""Relations between entities.

PULSE v0.1 accepted a member typed by another entity and projected it as an OWL
object property. The current language had lost that, so it could not state the
most basic ontological fact about a well: which well a wellbore belongs to.
These tests pin the restored behaviour.
"""

import unittest

from pulse_spatial.compiler import PulseModelError, compile_pulse
from pulse_spatial.domains import DomainError, domain_for_value
from pulse_spatial.model import Link
from pulse_spatial.projection import project_data_graph

SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
entity Well {
  property name: String
  state condition oneof [Drilling, Idle]
}
entity Wellbore {
  property position: Point crs C
  property parent: Well
  state phase oneof [Open, Cased]
}
instance w1: Well { name = "JX-101" condition = Drilling }
instance b1: Wellbore { position = point(1, 1) parent = w1 phase = Open }
"""


class RelationTests(unittest.TestCase):
    def _compile(self, source: str = SOURCE):
        return compile_pulse(source, "<test>")

    def test_a_relation_is_stored_as_a_link(self):
        model = self._compile()
        value = model.world.values[("b1", "parent")]
        self.assertIsInstance(value, Link)
        self.assertEqual(value.target, "w1")

    def test_a_relation_may_point_forwards(self):
        # Targets resolve after every instance is known, so declaration order
        # does not constrain the model's shape.
        source = SOURCE.replace(
            'instance w1: Well { name = "JX-101" condition = Drilling }\n', ""
        ) + 'instance w1: Well { name = "JX-101" condition = Drilling }\n'
        model = compile_pulse(source, "<test>")
        self.assertEqual(model.world.values[("b1", "parent")].target, "w1")

    def test_an_unknown_target_is_refused(self):
        source = SOURCE.replace("parent = w1", "parent = w9")
        with self.assertRaisesRegex(PulseModelError, "unknown instance"):
            self._compile(source)

    def test_a_target_of_the_wrong_entity_is_refused(self):
        source = SOURCE.replace("parent = w1", "parent = b1")
        with self.assertRaisesRegex(PulseModelError, "requires an instance of"):
            self._compile(source)

    def test_a_relation_may_not_declare_a_unit(self):
        source = SOURCE.replace("property parent: Well", 'property parent: Well unit "m"')
        with self.assertRaisesRegex(PulseModelError, "cannot declare a unit or CRS"):
            self._compile(source)

    def test_a_link_belongs_to_no_value_domain(self):
        # A relation target is a name but not a categorical state value, so the
        # enum domain must not claim it.
        with self.assertRaises(DomainError):
            domain_for_value(Link("w1"))

    def test_a_relation_projects_as_a_triple_between_instances(self):
        graph = project_data_graph(self._compile().world)
        self.assertIn("instance/b1> <", graph)
        self.assertIn("property/parent> <", graph)
        self.assertIn("instance/w1> .", graph)

    def test_a_relation_is_not_projected_as_a_signal(self):
        graph = project_data_graph(self._compile().world)
        self.assertNotIn("signal/b1.parent", graph)

    def test_the_projected_graph_parses(self):
        try:
            from rdflib import Graph
        except ImportError:  # pragma: no cover - optional dependency
            self.skipTest("rdflib is not installed")
        graph = project_data_graph(self._compile().world)
        self.assertGreater(len(Graph().parse(data=graph, format="turtle")), 0)


if __name__ == "__main__":
    unittest.main()
