"""Derived events leave the model.

Everything the projection previously emitted was an input: asserted geometry,
the evidence behind it, the obligations over it. The events a run derives are
what PULSE uniquely computes, and they left only as Python objects. A sustained
event has a beginning and an end by construction, so it projects as an OWL-Time
interval rather than as a PULSE invention.
"""

import json
import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.conditions import Atom, Condition
from pulse_spatial.domains import Interval
from pulse_spatial.model import STATE_ROLE, SpatialWorld, Zone
from pulse_spatial.projection import events_as_jsonl, project_events
from pulse_spatial.runtime import EventKind, GeofenceRule, TemporalSpatialRuntime

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)


def _events() -> list:
    world = SpatialWorld(
        zones={"SafeRange": Zone("SafeRange", Interval(2.0, 8.0), member="temperature")},
        values={("batch", "temperature"): 5.0, ("batch", "condition"): "Safe"},
        roles={("batch", STATE_ROLE): "condition"},
    )
    rule = GeofenceRule(
        name="Excursion",
        kind=EventKind.LEAVES,
        subject="batch",
        region="SafeRange",
        from_state="Safe",
        to_state="AtRisk",
        minimum_duration_seconds=600.0,
        condition=Condition(
            (Atom("temperature", "SafeRange", "coveredBy", negated=True),)
        ),
    )
    runtime = TemporalSpatialRuntime(world, START, rules=(rule,))
    collected = []
    step = runtime.update_at("batch", "temperature", 9.3, START)
    collected.extend(step.instantaneous)
    step = runtime.update_at("batch", "temperature", 9.4, START + timedelta(minutes=11))
    collected.extend(step.sustained)
    return collected


class EventProjectionTests(unittest.TestCase):
    def setUp(self):
        self.events = _events()
        self.graph = project_events(self.events)

    def test_the_run_produced_both_kinds(self):
        self.assertEqual(len(self.events), 2)

    def test_a_crossing_projects_as_an_instant(self):
        self.assertIn("a pulse:Crossing", self.graph)
        self.assertIn('pulse:kind "leaves"', self.graph)
        self.assertIn("event/0001/at", self.graph)

    def test_a_sustained_event_projects_as_an_owl_time_interval(self):
        # Its beginning and end are not invented for the projection: the
        # condition began holding at one instant and the deadline was reached at
        # another, and the runtime already records both.
        self.assertIn("a pulse:SustainedEvent", self.graph)
        self.assertIn("a time:Interval", self.graph)
        self.assertIn("time:hasBeginning", self.graph)
        self.assertIn("time:hasEnd", self.graph)
        self.assertIn("time:inXSDDateTimeStamp", self.graph)

    def test_the_beginning_and_end_are_the_recorded_instants(self):
        sustained = self.events[-1]
        self.assertIn(sustained.started_at.isoformat(), self.graph)
        self.assertIn(sustained.effective_at.isoformat(), self.graph)
        self.assertIn(sustained.emitted_at.isoformat(), self.graph)

    def test_events_reference_the_subject_and_zone_resources(self):
        self.assertIn("instance/batch", self.graph)
        self.assertIn("zone/SafeRange", self.graph)

    def test_no_events_gives_only_prefixes(self):
        graph = project_events([])
        self.assertIn("@prefix time:", graph)
        self.assertNotIn("pulse:Crossing", graph)

    def test_the_graph_parses(self):
        try:
            from rdflib import Graph
        except ImportError:  # pragma: no cover - optional dependency
            self.skipTest("rdflib is not installed")
        self.assertGreater(
            len(Graph().parse(data=self.graph, format="turtle")), 0
        )


class JsonLinesTests(unittest.TestCase):
    def setUp(self):
        self.lines = [
            json.loads(line) for line in events_as_jsonl(_events()).splitlines()
        ]

    def test_one_object_per_event(self):
        self.assertEqual(len(self.lines), 2)

    def test_a_crossing_carries_its_kind_and_zone(self):
        crossing = self.lines[0]
        self.assertEqual(crossing["type"], "crossing")
        self.assertEqual(crossing["kind"], "leaves")
        self.assertEqual(crossing["zone"], "SafeRange")

    def test_a_sustained_event_carries_all_three_instants(self):
        sustained = self.lines[1]
        self.assertEqual(sustained["type"], "sustained")
        self.assertIn("startedAt", sustained)
        self.assertIn("effectiveAt", sustained)
        self.assertIn("emittedAt", sustained)
        self.assertEqual(sustained["durationSeconds"], 600.0)

    def test_times_carry_an_offset(self):
        for record in self.lines:
            for key in ("startedAt", "effectiveAt", "emittedAt"):
                if key in record:
                    self.assertTrue(record[key].endswith("+00:00"))


if __name__ == "__main__":
    unittest.main()
