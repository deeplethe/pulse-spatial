"""Round-trip equivalence: a restart must be invisible.

The claim is not that a snapshot can be written and read back. It is that
snapshotting, restoring, and continuing gives exactly what continuing without
the restart gives. That is checked by running both and comparing, over a stream
that leaves every kind of state behind: a live monitor, a partially filled
window, a crossing count, a running total, and a deadband bit.
"""

import unittest
from datetime import datetime, timedelta, timezone

from pulse_spatial.compiler import compile_pulse
from pulse_spatial.persistence import SnapshotError, dumps, loads, snapshot
from pulse_spatial.runtime import TemporalSpatialRuntime

START = datetime(2026, 7, 30, 8, 0, tzinfo=timezone.utc)

SOURCE = """
model M version "0.1"
crs C = "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
region Zone crs C = polygon [[0,0],[10,0],[10,10],[0,10],[0,0]]
entity Rig {
  property position: Point crs C
  property flow: Decimal unit "L/s"
  state drive oneof [Stopped, Running]
  state health oneof [Normal, Alarm]
}
zone Steady over Rig.flow = range [0, 10] deadband 1
zone RunningZone over Rig.drive = oneof [Running]
signal Rig.starts = count(enters(drive, RunningZone), over 1 h)
signal Rig.mean = average(flow, over 5 min)
signal Rig.pumped = total(flow)
instance rig: Rig {
  position = point(5, 5) flow = 2 drive = Stopped health = Normal
}
process Surge(r: Rig) {
  when leaves(r.flow, Steady) for 10 min
  changes r.health: Normal -> Alarm
}
"""

#: Leaves a live monitor, a half-filled average window, one counted crossing,
#: an accumulated total, and a deadband bit that is currently outside.
PRELUDE = [
    (60, "drive", "Running"),
    (120, "flow", 4.0),
    (180, "position", None),
    (240, "flow", 14.0),
]

CONTINUATION = [
    (300, "flow", 15.0),
    (420, "drive", "Stopped"),
    (600, "flow", 9.5),
]


def _apply(runtime: TemporalSpatialRuntime, steps) -> list[tuple]:
    from pulse_spatial.geometry import Point

    seen = []
    for offset, member, value in steps:
        if member == "position":
            value = Point(6.0, 6.0)
        step = runtime.update_at("rig", member, value, START + timedelta(seconds=offset))
        seen.extend(
            (event.kind.value, event.subject, event.region)
            for event in step.instantaneous
        )
        seen.extend(
            ("sustained", event.specification, int((event.emitted_at - START).total_seconds()))
            for event in step.sustained
        )
    return seen


def _observable(runtime: TemporalSpatialRuntime) -> tuple:
    world = runtime.world
    return (
        runtime.current_time.isoformat(),
        runtime.pending_count,
        tuple(sorted((f"{a}.{b}", str(v)) for (a, b), v in world.values.items())),
        tuple(sorted(f"{a}.{b}.{c}={v}" for (a, b, c), v in world.membership_bits.items())),
    )


class RoundTripTests(unittest.TestCase):
    def _runtime(self) -> TemporalSpatialRuntime:
        return compile_pulse(SOURCE, "<test>").temporal_runtime(START)

    def test_a_restart_is_invisible(self):
        straight = self._runtime()
        expected_events = _apply(straight, PRELUDE) + _apply(straight, CONTINUATION)
        straight.advance_to(START + timedelta(minutes=30))

        before = self._runtime()
        events = _apply(before, PRELUDE)
        text = dumps(before)

        after = self._runtime()
        loads(after, text)
        events += _apply(after, CONTINUATION)
        after.advance_to(START + timedelta(minutes=30))

        self.assertEqual(events, expected_events)
        self.assertEqual(_observable(after), _observable(straight))

    def test_the_prelude_really_leaves_state_behind(self):
        # Round-trip equivalence would be vacuous if there were nothing to lose.
        runtime = self._runtime()
        _apply(runtime, PRELUDE)
        self.assertEqual(runtime.pending_count, 1)
        self.assertEqual(runtime.world.values[("rig", "starts")], 1)
        self.assertGreater(runtime.world.values[("rig", "pumped")], 0)
        self.assertTrue(runtime.world.window_samples)
        self.assertTrue(runtime.world.membership_bits)

    def test_a_snapshot_is_stable_text(self):
        runtime = self._runtime()
        _apply(runtime, PRELUDE)
        self.assertEqual(dumps(runtime), dumps(runtime))

    def test_a_restored_snapshot_snapshots_identically(self):
        before = self._runtime()
        _apply(before, PRELUDE)
        text = dumps(before)
        after = self._runtime()
        loads(after, text)
        self.assertEqual(dumps(after), text)


class RefusalTests(unittest.TestCase):
    def test_a_snapshot_from_another_model_is_refused(self):
        runtime = compile_pulse(SOURCE, "<test>").temporal_runtime(START)
        _apply(runtime, PRELUDE)
        text = dumps(runtime)

        changed = SOURCE.replace("range [0, 10] deadband 1", "range [0, 20] deadband 1")
        other = compile_pulse(changed, "<test>").temporal_runtime(START)
        with self.assertRaisesRegex(SnapshotError, "different model"):
            loads(other, text)

    def test_a_renamed_rule_is_refused(self):
        runtime = compile_pulse(SOURCE, "<test>").temporal_runtime(START)
        text = dumps(runtime)
        changed = SOURCE.replace("process Surge", "process Overflow")
        other = compile_pulse(changed, "<test>").temporal_runtime(START)
        with self.assertRaisesRegex(SnapshotError, "different model"):
            loads(other, text)

    def test_an_unknown_schema_is_refused(self):
        runtime = compile_pulse(SOURCE, "<test>").temporal_runtime(START)
        state = snapshot(runtime)
        state["schemaVersion"] = 99
        with self.assertRaisesRegex(SnapshotError, "schema"):
            loads(runtime, __import__("json").dumps(state))


if __name__ == "__main__":
    unittest.main()
