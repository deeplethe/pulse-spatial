# Windowed aggregates: design note

Status: design, not implemented. Written before coding, and after surveying how
the problem is already solved elsewhere.

The collected rules need two aggregate shapes, from two different literatures:

- **counts over a window** — ANSI/ISA-18.2 defines a chattering alarm by
  transitions per minute, and motor ratings limit starts "any time within a
  moving one hour period";
- **time-weighted averages** — every occupational exposure limit is one: ACGIH
  TLV 1 ppm as an 8-hour TWA, STEL 5 ppm over 15 minutes.

Both change with no new sample, because values age out of the window. That is
what the current joint clock does not admit, and the reason this needs designing
rather than extending.

## What others do

### Stream processing: a tick, by construction

Flink and Kafka Streams express a moving aggregate as a hopping window with a
size and a slide. A ten-minute window with a two-minute slide opens a new window
every two minutes and emits one result per window, so a threshold crossing is
observed at the next slide boundary rather than when it happens. State scales
with size divided by slide: a five-minute window sliding every thirty seconds
holds ten open windows at once.

That is a reasonable answer for computing aggregates. It is a poor answer here.
PULSE exists to be able to say exactly when and why a transition fired, and
quantizing the answer to a slide interval gives that up at the one point the
language is meant to be precise about.

### Runtime verification: exact, and long settled

Monitoring a bounded-time temporal property over a real-valued signal is a
studied field, and the exact treatment of piecewise-linear signals is standard
in it rather than novel:

- Koymans, *Specifying real-time properties with metric temporal logic*,
  Real-Time Systems 2(4):255–299, 1990 — bounded temporal operators.
- Maler and Nickovic, *Monitoring temporal properties of continuous signals*,
  FORMATS/FTRTFT 2004, LNCS 3253:152–166 — signal temporal logic.
- Donzé et al. — offline STL monitoring over piecewise-linearly interpolated
  signals.
- Deshmukh et al., *Robust online monitoring of signal temporal logic*, RV 2015
  and Formal Methods in System Design 2017 — the online algorithm.
- Basin et al., *Monitoring metric first-order temporal properties*, JACM 2015.

**The observation that a windowed average of a piecewise-constant signal is
piecewise linear, and that its threshold crossings are therefore solvable in
closed form, is prior art.** It was reached here independently and should be
credited, not claimed. What follows adopts the known technique.

### What is actually different here

Three things, none of which make the technique new:

1. **The signals are piecewise constant by decision, not by sampling.** PULSE
   uses sample-and-hold and explicitly refuses to interpolate between accepted
   values. STL monitoring usually assumes a piecewise-linear interpolation of
   the signal. Here only the *aggregate* is piecewise linear; the signal is not.
2. **Conditions are effectful.** An STL monitor observes a trace. A PULSE
   condition drives a state change, which other guards then read, so a flip
   feeds back into the system being monitored.
3. **The role separation has no analogue** in either literature.

None of that is a reason to invent a different technique. It is a reason the
integration needs care.

**This survey also found a gap in the submitted paper**: its 24 references
contain no temporal logic or runtime verification citation at all, although the
duration-qualified rule is a bounded temporal operator and the monitor lifecycle
is bounded-future monitoring. See `CAMERA-READY-REVISIONS.md` in the paper
directory.

## Design

### Windowed members

A windowed aggregate is a member computed from another member plus a window,
alongside the instantaneous derivations that already exist:

```
signal Alarm.chatter = count(transitions, over 10 min)
signal Sensor.exposure = average(h2s, over 8 h)
```

Retention is bounded by the window: a member keeps the samples inside it and
discards the rest as they age out.

### Breakpoints, not ticks

Both shapes change only at instants known in advance.

For a **count**, the value steps down when a sample leaves the window. Entry
instants are sample times; exit instants are sample time plus window. Both are
known when the sample arrives, so the value is piecewise constant and its
breakpoints are enumerable.

For an **average** over a sample-and-hold signal, write `A(t)` for the windowed
mean. Then

```
dA/dt = (x(t) − x(t−W)) / W
```

and both terms are piecewise constant, so `A` is piecewise **linear** with
breakpoints at each sample instant and each sample instant plus `W`. Between two
breakpoints `A` is a straight line, so `A(t) = threshold` is a linear equation
with a closed-form root.

Neither needs a resolution parameter. The schedule is derived from the data.

### Advance becomes a merged schedule

`advance_to(t')` currently fires due monitors and nothing else. It must become:

1. collect every scheduled instant in `(t, t']` — monitor deadlines, aggregate
   breakpoints, and computed threshold crossings;
2. process them in time order;
3. at each instant, run the existing per-sample order with the sample omitted:
   fire due timers, refresh aggregates, cancel, create, then immediate rules.

Reusing the per-sample order rather than inventing a second one is the point:
there is one ordering contract, and a time-driven step is a sample-driven step
without the sample.

### The frame property has to grow a second case

This is the part that is a redesign rather than an extension.

Today a condition can only flip at a sample, and
`evalCondition_stable_outside` says a condition reading no touched slot keeps
its value. With windowed members there are two kinds of transition:

- a **sample** at `t`, which changes the slots in its dependency closure —
  unchanged from today;
- an **advance** across `(t, t']`, which changes windowed slots whose
  breakpoints fall inside that interval.

So the property to prove becomes: *a condition reading no windowed member
cannot flip during an advance*, and *a condition reading windowed members can
only flip at one of their breakpoints*. The first is the direct analogue of the
existing theorem; the second is what licenses processing a finite schedule
instead of scanning continuously.

`PulseFormal.Signals` will need `signalAdvance` to carry the same treatment,
and the existing `signalAdvance` — which only fires due monitors — becomes the
no-windowed-member case.

### Exactness, stated honestly

The crossing root is computed in floating point, so it is deterministic — the
same stream gives the same instant — but not exact in the sense the geometry
kernel achieves with its rational fallback. A rational implementation is
possible and is not proposed now.

Separately, the runtime clock is `datetime`, whose resolution is one
microsecond, so a crossing instant is representable only to that resolution
whatever the arithmetic. **That is not the same concession as a slide interval.**
A microsecond is a property of the clock type every event in the system already
shares; a thirty-second slide is a parameter chosen to bound recomputation cost,
and it quantizes the answer by design. The first is a representation limit, the
second is an approximation.

## Sequencing

Counts first, then averages. Not by importance — both are standard — but
because they share machinery and counts need strictly less of it:

| Needs | Count | Average |
|---|---|---|
| Retain samples inside the window | yes | yes |
| Schedule at known future instants | yes | yes |
| Solve for a crossing between breakpoints | no | yes |

Counts build retention and scheduling and prove them against the frozen
experiments; averages add the root-finding step on top. Doing averages first
would introduce window management and root finding together, with nothing to
isolate a failure against.

Then the Lean side: extend the frame property to the advance case, and the
executable kernel's `signalAdvance` with it.
