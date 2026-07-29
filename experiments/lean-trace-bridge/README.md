# Generated Lean/Python observable-trace bridge

`TraceMain.lean` and the production Python runtime independently execute all 32
combinations of:

- initial sampled membership;
- membership at two successive moves; and
- presence or absence of a same-event immediate transition.
- presence or absence of a second grounded subject/rule that creates an
  equal-deadline timer after the first grounded rule.

Every case also includes a duration-qualified departure rule, same-time caller
ordering, and a final clock advance. The bridge compares both final states,
live-monitor count, ordered event subjects/kinds, effective times, and emission
times. Dual-rule cases check that equal-deadline monitors are discharged by
their unique compiler-assigned declaration rank, independent of source-name
spelling.

Regenerate the Lean fixture from `formal/lean` with:

```console
lake exe pulse_traces > generated-integrated-traces.json
```

Then compare the production runtime from the repository root:

```console
pulse-spatial-lean-trace-bridge --require-exact
```

The result is exact correspondence over this declared finite Boolean grid. It
is not a general refinement theorem between the Lean and Python runtimes.

## Multi-signal grid

The grid above moves one position per subject, so it cannot exercise a guard
spanning two signals. `SignalTraceMain.lean` drives `PulseFormal.Signals`, an
executable kernel that runs the condition lifecycle directly on membership bits
rather than on positions, and the production Python runtime replays the same
128 cases. Two members carry one zone each and a single duration rule requires
both to be outside. Each case varies:

- the initial membership bit of each member;
- which member the first sample touches, and to what value;
- which member the second sample touches, and to what value; and
- presence or absence of an immediate rule over the same condition.

The compared surface is the condition-driven lifecycle: final state, live
monitor count, and emitted sustained events. Per-zone instantaneous crossings
are a single-signal fact already covered by the spatial grid and are not
re-derived by the signal kernel.

The horizon stops at `t=3` rather than draining every timer. A monitor started
by the first sample has deadline 3 and fires; one started by the second has
deadline 4 and is still live at the end. Advancing far enough to drain both
would make the monitor count constant across all 128 cases and stop it
discriminating. As recorded, the grid produces six distinct observable
outcomes, so the agreement is not vacuous.

```console
lake exe pulse_signal_traces > generated-signal-traces.json
```

```console
pulse-spatial-signal-trace-bridge --require-exact
```
