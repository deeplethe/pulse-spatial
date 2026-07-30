# PULSE core calculus

Status: normative draft for the executable PULSE spatial-temporal kernel.

This document fixes the semantic contract against which the reference
implementation and experiments are tested.  It is deliberately a calculus of
the executable kernel, not of parsing, diagnostics, storage, or every future
surface-language construct.  A well-typed surface model is first resolved and
desugared to this core.

## 1. Static environment and domains

Let `I`, `R`, `K`, and `S_i` be finite sets of instance identifiers, region
identifiers, rule identifiers, and states declared for instance `i`.  Let
`G_c` be the domain of finite, valid geometries in coordinate reference system
`c`.  The supported executable geometry fragment is Point/Polygon.

The immutable environment is

```text
Γ = <crs, region, stateDomain, rule, sustained, constraint>
```

where:

- `crs(i)` and `crs(r)` give the declared CRS of an instance position and a
  region;
- `region(r) ∈ G_crs(r)` is a closed polygon;
- `stateDomain(i) = S_i` is non-empty;
- `rule` is a declaration-ordered finite sequence of guarded state rules;
- `sustained` is a finite map from unique names to positive-duration event
  specifications; and
- `constraint` is a finite sequence of normative predicates.

Primitive values are strings, booleans, finite integers/decimals, states, and
geometries.  The relevant judgments are:

```text
Γ ⊢ g : Geometry[c]
Γ ⊢ o : Observation[i, position]
Γ ⊢ a : Action
Γ ⊢ X ok
```

Spatial predicates are partial across CRSs.  No implicit transformation is
part of the core:

```text
Γ ⊢ point(i) : Point[c]    Γ ⊢ region(r) : Polygon[c]
-----------------------------------------------------  T-SPATIAL
Γ ⊢ coveredBy(point(i), region(r)) : Boolean
```

There is no corresponding rule when the two CRS indices differ.

## 2. Configurations, actions, and outcomes

A runtime configuration is

```text
X = <A, O, q, Q, t>
```

where `A : I ⇀ G` is authoritative asserted position, `O` is an append-only
sequence of observations, `q(i) ∈ S_i` is current state, `Q` is a finite map of
pending sustained-event monitors keyed by grounded specification identifier,
and `t` is an
offset-aware logical time.  A pending monitor is

```text
<name, event, subject, region, started, duration, rule?>
```

with `duration > 0` and deadline `started + duration`.

Core actions are:

```text
a ::= record(o)
    | move(i, g, t')
    | advance(t')
```

An outcome is either `ok(X', trace)` or `error(code, X)`.  Error outcomes
retain the input configuration; validation is therefore atomic.  Traces are
finite ordered sequences of instantaneous or sustained events.

Well-formedness `Γ ⊢ X ok` requires that all identifiers resolve, geometries
have their declared CRS, every `q(i)` belongs to `S_i`, observations are typed
and offset-aware, grounded monitor identifiers are unique, monitor subjects and
regions resolve, monitor durations are positive, and `t` is offset-aware.

## 3. Deterministic helper functions

The calculus uses total deterministic helpers on well-formed inputs:

- `due(Q,t')` returns monitors whose deadline is at most `t'`, sorted by the
  total key `(deadline,groundId)`. The compiler assigns `groundId` in process
  and compatible-instance declaration order; source spelling is not a
  tie-breaker, and unique grounded identifiers make ties unambiguous;
- `emit(X,due,t')` removes each due monitor, emits it with its semantic
  deadline and current emission time `t'`, and applies its attached rule only
  if the source state still matches;
- `membership(g,r)` is boundary-inclusive Point/Polygon membership;
- `cross(A,i,g)` enumerates regions in declaration order and returns `enters`
  or `leaves` when old and new sampled membership differ;
- `cancelStart(q,Q,events,t')` first cancels inverse monitors and then starts
  matching positive-duration monitors whose source-state guards hold in `q`, in
  declaration order; and
- `applyRules(q,events)` applies immediate rules in declaration order.  A
  later rule observes earlier state changes, and a source-state mismatch skips
  the rule.

The semantics is sample-and-hold.  It does not interpolate a segment between
accepted positions.  Consequently an outside-to-outside segment intersecting
a polygon emits no sampled crossing event.

## 4. Dynamic semantics

The main evaluation judgment is:

```text
Γ ⊢ <X,a> ⇓ outcome
```

Observation recording changes only the evidence component:

```text
Γ ⊢ o : Observation
---------------------------------------------------------------- RECORD
Γ ⊢ <<A,O,q,Q,t>, record(o)> ⇓ ok(<A,O·o,q,Q,t>, ε)
```

Time advance rejects backward time.  Otherwise it emits due monitors and then
sets the clock:

```text
t' ≥ t    D = due(Q,t')    emit(<A,O,q,Q,t>,D,t') = <A,O,q',Q',T>
---------------------------------------------------------------- ADVANCE
Γ ⊢ <<A,O,q,Q,t>, advance(t')> ⇓ ok(<A,O,q',Q',t'>, T)
```

A move performs every precondition check before mutation.  It then advances
time, derives crossings from the old and new accepted samples, commits the new
position, cancels/starts monitors, and applies immediate rules:

```text
t' ≥ t    Γ ⊢ g : Point[crs(i)]
Γ ⊢ <X,advance(t')> ⇓ ok(X0,Td)
E = cross(A0,i,g)
A1 = A0[i ↦ g]
Q1 = cancelStart(q0,Q0,E,t')
q1 = applyRules(q0,E)
---------------------------------------------------------------- MOVE
Γ ⊢ <X,move(i,g,t')> ⇓ ok(<A1,O0,q1,Q1,t'>, Td·E)
```

If no old position exists, `cross` returns the empty trace and the accepted
sample initializes `A(i)`.  When `t'=t`, `cross` still compares the previous
accepted sample with the new sample, so an equal-time move may emit a crossing
and cancel or start monitors even though no time elapses.  Timers already due
at `t` are emitted before the first equal-time move; multiple equal-time input
moves then follow caller order.

For any failed premise that is classified as a runtime validation error:

```text
validateΓ(X,a) = error(code)
---------------------------------------------------------------- ERROR
Γ ⊢ <X,a> ⇓ error(code,X)
```

## 5. Scenarios and the four modes

The authoritative mode is `A`; observed evidence is `O`; normative constraints
are immutable declarations in `Γ`; a hypothetical scenario is evaluated on a
deep clone.  Given a finite sequence of desugared assumption moves `as`:

```text
clone(X) = Xs    Γ ⊢ <Xs,as> ⇓* ok(Xs',T)
--------------------------------------------------------------- SCENARIO
Γ ⊢ scenario(X,as) ⇓ <Xs',T>       and the source X is unchanged
```

For a scenario over source configuration `X`, `t0` is the maximum of `X.t`, the
latest observation timestamp, and an optional explicit start. A scenario with
no active source runtime uses the compiled base world with an empty monitor set
and the latest observation timestamp (or the Unix epoch when there is no
observation). Assumption moves execute at `t0` in declaration order; `run d`
then executes `advance(t0+d)` before questions are answered. This advances the
discrete sample-and-hold clock and exposes due monitors; it does not introduce
continuous interpolation.

## 6. Projection relation

`πdata(X)` maps authoritative geometries to GeoSPARQL Feature/Geometry/WKT
resources, states to `pulse:state`, and each element of `O` to a distinct SOSA
Observation and Result.  `πshape(Γ)` maps supported normative predicates to
SHACL-SPARQL constraints using GeoSPARQL functions.  Hypothetical state is not
published unless explicitly requested.

Projection does not define execution.  For the supported CRS84 Point/Polygon
fragment, boundary-inclusive `coveredBy` is compared with GeoSPARQL Simple
Features `sfIntersects`, while strict `inside` is compared with `sfWithin`.
This mapping is deliberately fragment-specific: it relies on a Point subject
and Polygon region.  Boundary cases must be reported separately because the
relations intentionally differ.

## 7. Metatheory

The following statements are proof obligations for the long-paper version.
The implementation also exercises them through unit tests and bounded
exhaustive exploration; bounded exploration is supporting evidence, not a
general proof.

### Lemma 1 — helper functionality

For well-formed finite arguments, `due`, `emit`, `cross`, `cancelStart`, and
`applyRules` each return exactly one finite result.

*Proof sketch.* Each helper is a composition of finite map lookup, finite
declaration-order traversal, stable sorting by a total tuple key, and functional
replacement.  No helper contains a nondeterministic choice.

### Theorem 1 — preservation

If `Γ ⊢ X ok`, `Γ ⊢ a : Action`, and
`Γ ⊢ <X,a> ⇓ ok(X',T)`, then `Γ ⊢ X' ok`.

*Proof sketch.* By cases on `a`.  `record` appends an already typed
observation.  `advance` removes well-formed monitors and assigns only declared
rule targets.  `move` validates identifiers, time and CRS before assigning a
typed point; started monitors are drawn from `Γ`, inverse cancellation only
removes entries, and immediate rules assign declared targets.  All unchanged
components inherit their invariant from `X`.

### Theorem 2 — determinism

If `Γ ⊢ <X,a> ⇓ u1` and `Γ ⊢ <X,a> ⇓ u2`, then `u1 = u2`.

*Proof sketch.* Validation is functional.  In the successful cases, Lemma 1
fixes every intermediate result and all order-sensitive operations use explicit
orders.  The error rule preserves `X` and returns the unique validation code.

### Theorem 3 — record confinement

If `Γ ⊢ <X,record(o)> ⇓ ok(X',ε)`, then
`X'.A=X.A`, `X'.q=X.q`, `X'.Q=X.Q`, and `X'.t=X.t`.

*Proof.* Immediate from RECORD.

### Theorem 4 — scenario isolation

If `Γ ⊢ scenario(X,as) ⇓ <Xs',T>`, every component of source `X` is unchanged.

*Proof sketch.* SCENARIO evaluates only from `clone(X)`.  Core steps replace
or mutate containers reachable from the clone; the clone operation shares no
mutable container with `X`.

### Theorem 5 — finite time advance

For well-formed finite `Q` and `t' ≥ t`, `advance(t')` terminates and emits at
most `|Q|` sustained events.

*Proof.* `due(Q,t')` is finite.  `emit` removes exactly one distinct keyed
monitor per iteration and starts no monitor.

### Theorem 6 — atomic failure

If `Γ ⊢ <X,a> ⇓ error(code,Xe)`, then `Xe=X`.

*Proof.* Immediate from ERROR and the requirement that validation precedes
mutation.

### Conditional theorem 7 — projection adequacy

Assume a GeoSPARQL processor implements the standard interpretation of CRS84
WKT Point/Polygon literals and the selected relation.  For every supported
authoritative pair `(i,r)`, evaluating that relation over `πdata(X)` returns the
same Boolean as the corresponding PULSE predicate.

This theorem is conditional on the external processor and geometry model.  The
Apache Jena experiment tests the premise and conclusion over topology cases and
real trajectories; it does not turn implementation agreement into a proof of
GeoSPARQL conformance.

## 8. Mechanized safety kernel

`formal/lean` contains a Lean 4.30.0 model of the pure transition-safety
kernel. It represents authoritative positions, append-only observations,
logical time, sampled crossings, finite pending monitors, atomic outcomes, and
scenario execution. The following declarations are accepted by `lake build`
without `sorry` placeholders:

- `preservation`;
- `determinism`;
- `observation_noninterference`;
- `scenario_isolation`;
- `finite_advance`; and
- `atomic_failure`.

`PulseFormal.Monitors` additionally models duration-qualified rules over the
crossing events produced by the core. It proof-checks:

- `cancelled_not_in_cancelMatching` and
  `cancelMatching_member_not_cancelled`;
- `startFor_guard_holds`, `startFor_deadline_exact`, and `startFor_future`;
- `reconcile_future` and `reconcileAll_future`; and
- `reconcile_length_le` and `reconcileAll_length_le`.

Together these establish that an opposite crossing removes a matching pending
monitor, a matching trigger creates a monitor only when its source-state guard
holds, the monitor has the rule-defined deadline, positive durations keep
reconciled deadlines in the future, and a finite event batch can add no more
than `events.length * rules.length` monitors.

`PulseFormal.Compiler` adds a post-parse surface language and a deterministic
Core IR. It performs identifier resolution, duration-unit normalization, and
scenario desugaring. The checked declarations include:

- `compileRule_preserves_fields` and `compileRule_preserves_guard`;
- `compileRule_preserves_wellTyped` and `compileRule_deadline_exact`;
- `compileScenario_preserves_horizon` and
  `compileScenario_preserves_wellTyped`; and
- `compileScenario_simulates_execution`.

The last theorem relates the post-parse subset's scenario semantics to
`Core.run` over the generated move/advance action sequence. A Lean executable
emits canonical IR for Listing 1.1; a Python regression test compiles the actual
`.pulse` file and requires byte-identical IR. These are conditional/local
compiler lemmas for the mechanized subset. The cross-implementation result
currently covers the paper model rather than every accepted Python program.

The mechanization is intentionally narrower than this normative draft. It
abstracts geometry as an environment-supplied total Boolean membership
function and does not yet encode the text parser, RDF projection, or a general
refinement relation to every Python compiler/runtime path. The integrated
module executes declaration-ordered state updates, but proves no general state-
domain preservation theorem. Consequently the development checks selected
transition, monitor, and paper-subset compilation disciplines; it is not a
mechanized proof of the floating-point geometry kernel or full-language
refinement.

## 8b. Conditions and the joint clock

A duration-qualified rule denotes a condition with a lifetime rather than an
event to be matched. Write `m(x, Z)` for the membership bit of signal `x` in
zone `Z`. Then:

- `enters(x, Z)` denotes the atom `m(x, Z)`;
- `leaves(x, Z)` denotes its negation.

A guard is a conjunction of such atoms. A monitor starts when the conjunction
flips false to true and is cancelled when it flips true to false. For a
single-atom guard this coincides exactly with the crossing that previously
drove the monitor directly, so the generalization is conservative; the
implementation is checked against that claim rather than assuming it.

**Joint clock.** Signals are sampled independently. Each holds its last value
between its own samples, so a configuration assigns every `(subject, member)`
its most recent value. A condition is re-evaluated whenever any signal it
mentions is sampled, against the new value of that signal and the held values
of the others. Only conditions mentioning the sampled member can flip, so the
re-evaluation is restricted to those, and the restriction is sound precisely
because the remaining atoms read unchanged values.

Two consequences are observable and intended:

1. With `leaves(p, Z) and leaves(t, R)`, the monitor starts at the sample of
   whichever signal completes the conjunction, and the deadline is measured
   from that sample rather than from the earlier one.
2. Either signal recovering cancels the monitor, because either flips the
   conjunction to false.

**Undefined atoms.** An atom whose signal has no value, or whose zone cannot be
evaluated against that signal, is false — including when negated. Without this
rule a subject with no position would satisfy `leaves(...)` and emit events for
a signal that was never sampled.

**Mechanization.** `PulseFormal.Conditions` checks this section in Lean 4.30.0
against an abstract `Assignment : Id → Id → Bool`, so geometry stays opaque here
exactly as it does in `PulseFormal.Core`. The module proves:

- *conservativity* — `starts_positive_iff_enters` and
  `starts_negated_iff_leaves` show a single-atom condition flips precisely on
  the corresponding crossing, and `cancels_negated_iff_enters` gives the
  cancellation direction;
- *joint clock soundness* — `evalCondition_stable_of_not_mentions` shows a
  condition not mentioning the sampled member keeps its value, and
  `no_flip_of_not_mentions` and `startComposite_empty_of_not_mentions` lift
  that to the lifecycle, which is what licenses restricting re-evaluation to
  mentioning conditions rather than leaving it an unchecked optimization;
- *the same, once members can be derived* — a sample refreshes everything
  computed from the sampled member, so `UpdatesOnly` no longer describes what a
  sample does. `UpdatesOutside` quantifies over the touched set instead, and
  `updatesOnly_iff_outside_singleton` shows the original is its singleton case,
  so the generalization subsumes rather than replaces. `mentionsAny` is exactly
  what the runtime computes over the dependency closure,
  `not_mentionsAny_forall` connects it to the per-atom condition, and
  `evalCondition_stable_outside`, `no_flip_outside`,
  `startComposite_empty_outside`, and `applyCompositeImmediates_quiet_outside`
  carry the frame property through to the lifecycle. Without these the
  implementation's skip would be justified only for models with no derivations;
- *cancellation and start obligations* — `cancels_of_atom_false` and
  `starts_requires_every_atom`;
- *lifecycle* — `startComposite_deadline_exact` fixes the deadline to the
  sample that completed the conjunction, with `startComposite_guard_holds`,
  `startComposite_future`, and `startComposite_length_le` alongside.

`PulseFormal.Signals` carries the executable step and covers the rest of one
sample:

- *emission* — `signalSample_trace` and `signalAdvance_trace` pin a step's trace
  to exactly the due monitors; `due_deadline_reached` shows an emission only
  follows a reached deadline; `due_not_remaining` shows a due monitor is
  dropped, so it emits at most once; `dueEvents_effective_le_emitted` fixes the
  reported times;
- *ordering within a sample* — `signalSample_pending_decomposition` records that
  cancellation runs before creation, and `starts_cancels_exclusive` shows that
  order is not load bearing, since no rule can be both cancelled and started by
  one sample. The `decide`-checked
  `monitor_creation_precedes_immediate_regression` distinguishes the two
  possible orders of monitor creation and the immediate pass: only the
  documented one both creates the monitor and fires the immediate rule;
- *the immediate pass* — `applyCompositeImmediate_no_start`,
  `applyCompositeImmediate_guard_fails`, and
  `applyCompositeImmediate_other_subject` bound what a rule may change, and
  `applyCompositeImmediates_quiet_of_not_mentions` extends the frame property
  through the whole pass.

**Advancing time.** A windowed aggregate changes with no sample at all, when a
value leaves its window, so an advance is no longer inert on the assignment.
`advanceWindows` models the schedule as a list of bit updates, each touching only
the windowed members, and:

- `advanceWindows_nil` — an advance with no breakpoint in the interval changes
  nothing, which is what licenses walking a finite schedule rather than
  re-evaluating continuously;
- `advanceWindows_updatesOutside` — however long the schedule, an advance
  touches only windowed members;
- `evalCondition_stable_during_advance`, `no_flip_during_advance`, and
  `startComposite_empty_during_advance` — a condition reading no windowed member
  keeps its value across the whole advance, so the runtime may skip it there
  exactly as it does at a sample.

Nothing in these needs to know what a window is. An advance is an update whose
touched set is the windowed members, so the frame results already proved apply
unchanged; what is new is that they compose along the schedule.
`signalAdvanceOver` carries the same shape in the executable kernel, and
`signalAdvanceOver_nil` shows the previous advance is its empty-schedule case,
so adding windowed aggregates does not change what an advance did before.

The executable kernel samples a set of members rather than one:
`signalSampleTouched` replaces the bits of everything a sample touches, its
input together with whatever is computed from it. `updateTouched_updatesOutside`
supplies the frame premise, `signalSampleTouched_starts_nothing_outside` is the
executable form of the skip, and `updateTouched_singleton` shows the previous
single-member sample is the singleton case, so the generalization does not
change what the kernel did before — the existing fixtures regenerate
identically.

Two limits remain. The fold over immediate rules is not characterized, so which
rule wins when several could fire is fixed by the definition rather than by a
theorem. And no theorem relates either module to the Python runtime: that
correspondence is the finite trace bridges, not refinement.

**Excluded.** Disjunction and nested negation are not in the guard language;
only conjunctions of atoms are. A guard ranges over one process parameter, so
no condition spans two subjects. Conditions are re-read once per sample, before
any immediate rule of that sample writes, so an immediate rule does not observe
a condition change caused by an earlier immediate rule in the same sample.

## 8c. Arrival order and event order

The runtime refuses to move backwards, and that refusal is deliberate: its
determinism is defined over an ordered sample sequence, so absorbing a sample
older than the clock would make the trace depend on delivery. A real feed,
however, delivers out of order, and refusing it outright makes the runtime
unusable rather than careful.

`pulse_spatial.streaming` separates the two orders. Samples may arrive in any
order; a watermark and a bounded buffer restore event order before anything
reaches the runtime, whose semantics are unchanged. Writing `L` for the allowed
lateness and `H` for the greatest event time seen so far, the watermark is
`H - L`, and a buffered sample is released once the watermark reaches its event
time. Released samples are ordered by `(observed_at, subject, member)`, a key
mentioning no arrival information.

**Arrival-order independence.** For a conflict-free stream whose reordering
stays within `L`, the released order, the emitted events, and the final
configuration are the same for every arrival permutation, and equal to feeding
the samples to the runtime directly in event order. This is checked
exhaustively over all permutations of fixed streams, spatial and numeric, in
`tests/test_streaming.py`.

Two situations are refused rather than resolved, because neither has a
deterministic answer:

- a sample below the watermark has missed its place, and is handled by the
  declared `LatePolicy` — `REJECT` raises, `DROP` discards and counts — rather
  than silently reordering settled history;
- two samples sharing subject, member, and instant conflict, since their
  relative order is precisely what arrival order would decide. This is detected
  at admission, so it is caught whether or not the twin has already been
  consumed, and within the reordering window, beyond which a repeat is late
  anyway.

**Excluded.** Recomputing settled history to absorb a late sample is not
supported and is not a gap to be filled later: it would make the trace a
function of arrival order, which is the property this layer exists to remove.
No progress guarantee, delivery guarantee, or throughput claim is made; the
buffer is in-memory and does not survive a restart.

## 9. Claims intentionally excluded

The core does not claim continuous trajectory intersection, automatic CRS
transformation, probabilistic observation fusion, rule confluence, full
GeoSPARQL conformance, or equivalence between operational traces and arbitrary
RDF entailment regimes.  Declaration order is semantic, so confluence is not a
goal.
