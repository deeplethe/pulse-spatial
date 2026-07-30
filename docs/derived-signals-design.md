# Derived signals: design note

Status: design, not implemented. Written before coding so the semantic
decisions are made deliberately rather than discovered while writing.

The drilling rule collection in `experiments/modeling-study/CANDIDATES.md`
produced two gaps that had not been predicted from reading the implementation:

- **P4** `flow_out > flow_in` compares two live signals. A zone is a fixed
  region of one signal's value space, so this is not a membership test against
  anything.
- **P5** The ECD window is bounded by pore pressure and fracture gradient, both
  varying with depth. Zone bounds are constants.

## Both reduce to derived members

Neither needs a new kind of zone.

P4 becomes a derived member and a constant zone:

```
delta = flow_out - flow_in        zone: (-inf, 0]
```

This is not a trick. The industry already calls this differential flow and
monitors it directly.

P5 becomes two margins, because `a <= x <= b` iff `x - a >= 0` and `b - x >= 0`:

```
margin_low  = ecd - pore_pressure           zone: >= 0
margin_high = fracture_gradient - ecd       zone: >= 0
```

Again this is closer to how the requirement is stated than a moving interval
would be: engineers speak of margin to the window, not of a window that moves.

The consequence matters more than the encodings. Zones stay **constant**, so
`membership(value, spec, predicate)` keeps its signature and the mechanized
`Assignment : Id -> Id -> Bool` keeps its shape. The concern that dynamic zones
would force the frame property to be re-proved does not arise.

## The real dividing line

Not derived versus raw, but whether a derived value can change on its own.

### Instantaneous derived members

Arithmetic over currently held values, and the rate of change between
consecutive samples. These change only when an input is sampled.

Rate of change belongs here, which is the important part: `(v - v_prev) /
(t - t_prev)` is sample-triggered, so a drop in ROP or a spike in standpipe
pressure — the bulk of what the rule collection needs — costs no new temporal
semantics.

The frame property generalizes by one step. Today it reads "sampling `m`
changes only `m`'s bits". It becomes "sampling `m` changes only the bits of
`affects(m)`", the transitive closure of members derived from `m`. The theorem
becomes "a condition mentioning no member of `affects(m)` cannot flip", and the
induction is unchanged: `member != m` becomes `member notin affects(m)`.

Requires: an acyclic dependency graph over members, rejected at compile time if
cyclic.

### Time-dependent derived members

Windowed aggregates change with no new sample, because old values age out of
the window. These are what would break the joint clock, and they split again by
the shape of the value.

| Aggregate | Shape | Can flip at |
|---|---|---|
| count, max, min, exists, all | piecewise constant | sample instants and expiry instants |
| average, integral | piecewise linear | any instant; requires solving for the crossing |

The piecewise-constant family needs **no tick**. When a value enters a
24-hour window, the instant it leaves is already known, and scheduling work at a
known future instant is exactly what the monitor deadline mechanism does.
Reusing it keeps determinism intact and introduces no resolution parameter.

That distinction is the reason to implement this family and defer the other.
A periodic re-evaluation tick would introduce an arbitrary resolution into the
runtime, which contradicts the geometry kernel's deliberate refusal to carry an
epsilon.

## What is excluded, and what to do when a project needs it anyway

An excluded capability is only honest if there is an answer for the engineer who
needs it. Three tiers, strictly ordered — each one gives up more than the last.

### Tier 1: restate it inside the model

Preferred, and often a better model of the requirement than the thing that could
not be expressed.

A moving exclusion region becomes a distance:

```
distance(crane.position, exclusion_zone) <= 50 m
```

Safety rules are written as clearances, not as polygons to stay out of, so this
is closer to the source text than a moving polygon would be. It needs the
derived layer to call domain-provided functions rather than only arithmetic,
which is an interface decision, not a new mechanism.

It also needs cross-subject reads, since a distance is a quantity between two
objects. **This reorders the roadmap**: cross-subject conditions were ranked
below derived signals, but they are a prerequisite for the moving-region
answer, so they cannot stay deferred if moving regions are a real requirement.

### Tier 2: declare the approximation inside the model

For piecewise-linear aggregates, state the evaluation cadence in the model:

```
signal smoothed = average(temperature, over 5 min, every 30 s)
```

This is not the hidden runtime tick rejected above. The resolution is written
down, owned by the modeller, versioned with the model, and replayable. The
determinism claim survives in the form that matters: the same stream and the
same declared cadence give the same result. The honest statement is that the
crossing is detected at the declared resolution rather than at its exact
instant.

### Tier 3: compute it outside the model

Have the pipeline or edge gateway deliver `temperature_avg_5min` as its own
sampled signal, which PULSE consumes as raw.

This works today and needs nothing. It also moves a contract site out of the
model, which is precisely what this project criticises in composed
alternatives: the smoothing policy is then unchecked, unreplayable, and absent
from the evidence chain. It is a recorded concession, not a default.

### The rule that keeps the tiers honest

An inexpressible rule must fail at compile time, naming the missing capability.
It must never become an encoding that runs and is subtly wrong. The compiler's
existing rejections set the standard here.

## Sequencing

1. Instantaneous derived members, including consecutive-sample rate of change.
   Covers most of the rate-of-change rules, plus P4 and the numeric part of P5.
   Lean cost is generalizing one frame theorem from an inequality to a set
   membership.
2. Piecewise-constant windowed aggregates, reusing the deadline mechanism.
   Covers compliance phrasing such as "three excursions in 24 hours".
3. Excluded, with the tiers above as the answer: piecewise-linear aggregates
   because they require solving for crossings, and moving spatial regions
   because they require domain functions and cross-subject reads.

Whether cross-subject reads move ahead of step 2 depends on whether the screened
rule set actually contains moving-region or inter-object requirements. That is a
question for the domain screening, not for this note.
