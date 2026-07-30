# PULSE

PULSE is an ontology modeling language whose models execute.

A model declares what exists — entities, relations between them, typed
properties, positions, and finite state domains — in the way a schema language
does. It also declares what changes those things: zones over a signal's value
space, guards that must hold for a duration, and the state transitions they
drive. The two are one source, checked together, rather than a schema beside a
separate rule engine.

The distinctive commitment is that a proposition is not free-floating. The same
content means different things depending on the role it plays, and PULSE keeps
the roles apart with different write effects:

| Role | What it answers | Write effect |
|---|---|---|
| Asserted | What is authoritatively the case | The accepted state |
| Observed | What was measured, by which source, with what confidence | Evidence only; never the accepted state |
| Normative | What must or must not hold | Nothing; read-only obligation |
| Hypothetical | What would follow if things were otherwise | An isolated branch; the source is unchanged |

OWL/RDF, GeoSPARQL, SOSA, and SHACL are **generated views**. The PULSE model is
the authoritative representation, and no reverse round trip is claimed.

## What it is not

Structural expressiveness is deliberately small, and smaller than a schema
language you would choose for classification alone. There is no subsumption or
inheritance, no cardinality, and no reasoner. PULSE is worth using where the
operational contract matters — where evidence must not silently become fact,
where a counterfactual must provably not disturb the record, and where you have
to be able to say afterwards why a transition fired. For taxonomy and
classification, use an ontology language built for it.

It is also a research prototype, not a GeoSPARQL, OGC Moving Features, or ISO
conformance implementation. `REPRODUCE.md` maps every claim to a command, and
`docs/evaluation-plan.md` records what each result may and may not be said to
show.

The accompanying paper pins the artifact at tag `v0.1.0-alpha`; work after that
tag continues on branches and is not part of what the paper reports.

## Modeling constructs

```pulse
entity Pump {
  property rate: Decimal unit "L/min"
  state drive oneof [Running, Stopped]
}

entity DrillString {
  property position: Point crs C
  property torque: Decimal unit "kNm"
  property pump: Pump                       // a relation, projected as an
  state condition oneof [Free, Sticking]    // OWL object property
}

// Members computed from others: instantaneously, or over a moving window.
signal DrillString.torque_rate = rate(torque)
signal DrillString.peak        = max(torque, over 10 min)
signal DrillString.trough      = min(torque, over 10 min)
signal DrillString.swing       = difference(peak, trough)
signal Pump.starts             = count(enters(drive, Circulating), over 1 h)
signal Pump.exposure           = average(rate, over 8 h)
signal Pump.pumped             = total(rate)          // accumulates, no window

// A deadband makes leaving and returning use different bounds, so a value
// sitting on the boundary crosses once instead of on every sample.
zone NormalTorque over DrillString.torque = range [0, 25] unit "kNm" deadband 1
zone Circulating  over Pump.drive = oneof [Running]

// A guard may leave the subject and follow a relation to reach another object.
process DifferentialSticking(s: DrillString) {
  when leaves(s.torque, NormalTorque) and inside(s.pump.drive, Circulating) for 5 min
  changes s.condition: Free -> Sticking
}
```

A **zone** is a named region of one member's value space. Polygons, numeric
intervals, and finite value sets are the three domains; the runtime and its
safety results are written against the membership bit, not against geometry, so
a domain is added by registering one rather than by changing the kernel.

A **signal** is a member computed from others. Instantaneous ones — a
difference, a rate, a ratio — change only when an input is sampled. Windowed
ones — a count of crossings, an average, an extreme, a running total — also
change as values age out, with no sample at all. Their breakpoints are known in
advance, so the runtime schedules them exactly and never re-evaluates on a tick;
a threshold met between samples is solved for, not waited for. A signal is
readable but never assignable, since its value follows from its inputs.

A **deadband** makes a zone stateful: leaving uses the plain bounds and
returning uses tightened ones. Without it a noisy value on a boundary crosses on
every sample, and a duration-qualified rule cancels its own monitor each time, so
a genuinely sustained excursion is never reported. The failure mode is a missed
alarm rather than a repeated one.

`examples/` carries the executable models these fragments come from, including
[`stuck_pipe.pulse`](examples/stuck_pipe.pulse),
[`well_influx.pulse`](examples/well_influx.pulse), and
[`wellbore_structure.pulse`](examples/wellbore_structure.pulse).

## Spatiotemporal execution

The spatial and temporal machinery is the most developed part of the language
and the subject of the accompanying paper. In spatial terms the four roles read:

| Role | Spatial question |
|---|---|
| Asserted | Where is the object authoritatively believed to be? |
| Observed | Where was it measured, by which source, with what uncertainty? |
| Normative | Where must or must not it be? |
| Hypothetical | What would happen if it were somewhere else? |

The executable slice derives `enters` and `leaves` events from position
changes, applies declaration-ordered geofence rules, keeps observations from
overwriting asserted positions, and evaluates scenarios on cloned temporal
configurations. Compiled runners reject undeclared subjects before mutation.
Source is parsed into an immutable typed document and then compiled into a
validated runtime model; syntax and semantic failures are kept distinct.
Duration-qualified spatial events use an explicit discrete sample-and-hold
clock: an inverse crossing before the deadline cancels the pending event, while
a reached deadline records start, effective, and emission times separately. A
guarded duration rule starts a monitor only when its source state matches at the
crossing and rechecks that state before applying the deadline transition.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .[test]
.\.venv\Scripts\python -m unittest discover -s tests -v
```

Compile the example and execute its counterfactual reroute:

```powershell
.\.venv\Scripts\pulse-spatial examples\cold_chain_geofence.pulse `
  --scenario EmergencyReroute `
  --emit-projections build\projections `
  --validate-projections
```

The command reports the model inventory, normative violations, derived
`leaves` event, and scenario answers as JSON. The example's asserted position
remains inside `ColdZone`; its later GPS observation is outside but does not
silently replace that assertion. The scenario moves an isolated copy and
changes its state from `Safe` to `AtRisk`.

The exact paper listing is also executable. By default its relative scenario
clock starts at the latest observation timestamp; the API can instead clone an
active runtime's state, clock, and pending monitors. It applies assumptions in
declaration order and advances the isolated branch through the declared horizon:

```powershell
.\.venv\Scripts\pulse-spatial examples\paper_cold_chain_st.pulse `
  --scenario Reroute
```

Projection export writes two UTF-8 Turtle files. The data graph combines
asserted GeoSPARQL geometry and SOSA observations while retaining PULSE role
annotations. The shapes graph expresses normative geofences as SHACL-SPARQL.
Executing those shapes requires a SHACL engine with GeoSPARQL function support;
SHACL Core alone is insufficient.

The optional reference validator executes the generated shapes with pySHACL
and supplies `geof:sfWithin` and `geof:sfIntersects` through Shapely/GEOS. It
compares conformance and violation counts with the internal PULSE validator.
This is a cross-view parity backend, not a claim of full GeoSPARQL conformance.

No runtime dependency is required for the core topological kernel. The
`validation` extra adds pySHACL and Shapely/GEOS for independent projection
checks. A pinned Apache Jena GeoSPARQL 6.1.0 container provides a genuinely
external query-engine comparison without adding Java to the core runtime.
A Lean 4.30.0 project checks an integrated paper-subset model that composes
surface-to-Core compilation, clocks, sampled crossings, monitor lifecycle,
deadline-guarded state changes, and compiled ordered immediate rules. It is not
a general refinement of the Python runtime. The Python compiler exports the
same canonical IR for the executable paper listing, and both runtimes generate
identical observable traces for a 32-case model/action grid. A pinned PostgreSQL
18/PostGIS 3.6 container supplies an on-disk GiST-indexed
database baseline.

## Executed real-trajectory experiment

The repository includes an executed NOAA IBTrACS experiment, not only toy
examples. It replays 223 tropical-cyclone tracks (13,784 points and 13,561
consecutive transitions) through an experiment-defined geofence and compares
the complete event-label trace with a Shapely/GEOS reference implementation.
The two paths produced 0 mismatches across all transitions, including 38
event-bearing transitions. See the
[`experiments/ibtracs` protocol and provenance](experiments/ibtracs/README.md)
and the
[`machine-readable result`](experiments/ibtracs/results/ibtracs-last3years-2026-07-19.json).

This result supports execution feasibility and event-label parity for the
tested Point/Polygon workload. It is not a claim of full GeoSPARQL conformance,
geodesic accuracy, prediction quality, or industrial performance.

The scale run uses the official `since1980` subset rather than the small
checked-in snapshot. It loads 4,775 tracks; 4,768 contain at least two accepted
points and therefore contribute replay transitions. The workload has 300,033
points and 295,258 transitions from 1980--2025 across seven basins. All 571 event-bearing
transitions agree with the GEOS path. The five-zone duration run evaluates
1,476,290 transition-zone pairs, including 4,800 instantaneous and 12,831
sustained events, with zero membership, event, or timestamp differences. The
143 MB source is downloaded by DOI/URL and verified by SHA-256; it is not
vendored into the repository.

A second executed experiment covers five overlapping study zones and
duration-qualified events. Across 67,805 transition-zone pairs, PULSE and a
separately implemented GEOS plus event-sweep baseline had zero membership,
instantaneous event, or sustained-event mismatches. The run produced 175 instantaneous and
475 sustained events at 6, 12, and 24-hour thresholds. See the
[`spatiotemporal experiment`](experiments/spatiotemporal/README.md).

A third experiment freezes one cold-chain trajectory and policy, then executes
it as PULSE, a GeoSPARQL/SOSA/OWL-Time + SHACL + workflow composition, and an
MF-JSON Prism + workflow composition. All three reproduce the same cancellation,
duration-qualified event, and final state. The checked-in artifact metrics are
descriptive rather than a usability claim; see the
[`composition comparison`](experiments/composition/README.md).

A companion mutation-sensitivity experiment enumerates 37,440 traces over a
declared finite temporal grid. PULSE and a separately implemented,
researcher-authored reference workflow
match all 37,440; each of ten single-field semantic mutants is distinguished,
with 1,680--11,024 counterexample traces depending on the operator. This is
finite-domain contract sensitivity rather than language superiority, usability,
or defect prevalence; see the same
[`composition protocol`](experiments/composition/README.md).

A fourth experiment probes the Point/simple-Polygon kernel with 89 valid
boundary, concavity, ring-orientation, and numeric-scale cases plus 9 explicit
rejection cases. Of the 89 valid cases, 86 use CRS84 and form the shared
Jena/PostGIS projection subset. The checked-in run has zero differences from
Shapely/GEOS and rejects all invalid inputs as declared. This is a differential
regression corpus, not an OGC or GeoSPARQL conformance suite; see the
[`topology corpus`](experiments/topology/README.md).

A fifth experiment replays one frozen 91-point IBTrACS track through the full
four-role chain: evidence recording, explicit authoritative acceptance,
duration-qualified process execution, guarded normative validation, an
isolated scenario, and RDF/SHACL projection. All checks pass and internal
validation matches the projected result; see the
[`end-to-end protocol`](experiments/end-to-end/README.md).

A sixth experiment checks whether six declared semantic policies are
observable by executing a counterexample against one alternative per policy.
All six alternatives change authoritative state or an event trace; see the
[`semantic sensitivity protocol`](experiments/semantic-sensitivity/README.md).

A seventh experiment evaluates the generated graph with unmodified Apache Jena
GeoSPARQL 6.1.0. The expanded 86 x 86 topology cross product produces 7,396
query rows, including 56 intended boundary pairs, with zero differences for
`sfWithin`, `sfIntersects`, `sfDisjoint`, and `sfTouches`; see the
[`external GeoSPARQL protocol`](experiments/geosparql-external/README.md).
The identical 7,396-pair graph is now also executed independently by
PostgreSQL/PostGIS using `ST_Within`, `ST_CoveredBy`, `ST_Disjoint`, and
`ST_Touches`, again with zero mismatches. This supplies a shared-workload
PULSE/Jena/PostGIS triangulation rather than comparisons over unrelated data.

An eighth experiment supports the general proofs with bounded exhaustive
checking. Every sequence through a four-position abstraction up to depth four
is executed twice. The recorded run performs 3,534 determinism, preservation,
finite-advance, atomic-failure, observation, and scenario checks with no
failure; see the [`formal property protocol`](experiments/formal-properties/README.md).

A ninth evidence path checks transition, monitor, compiler, and integrated
execution models in Lean 4.30.0. Lean checks preservation, deterministic evaluation, observation
non-interference, scenario isolation, finite time advance, and atomic failure.
It also models duration-qualified rule matching, opposite-crossing monitor
cancellation, and state-guarded monitor creation, proving guard eligibility,
exact deadlines, future-deadline preservation, cancellation filtering, and a
finite batch-growth bound.
The `PulseFormal.Compiler` module additionally resolves names, normalizes
seconds/minutes/hours, lowers Point assumptions and scenario horizons to Core
actions, compiles immediate as well as duration rules, and proves preservation of rule triggers, source-state guards,
positive durations, exact deadlines, finite horizons, and scenario execution
under that desugaring. The Python compiler and Lean exporter produce the same
canonical IR for `examples/paper_cold_chain_st.pulse`; CI regenerates both
sides and rejects drift. `PulseFormal.Integrated` composes due-timer state
updates, sampled crossings, pre-immediate monitor reconciliation, ordered
immediate transitions, and multi-action execution; it also contains a
well-formedness predicate and proof-checked same-event ordering regression.
`PulseFormal.Conditions` mechanizes the conjunctive guard language over an
abstract membership assignment. It proves that a single-atom condition flips
exactly on the corresponding crossing, so conditions generalize the earlier
crossing-driven lifecycle without changing it; that a condition not mentioning
the sampled member cannot flip, which is what makes the runtime's restricted
re-evaluation sound rather than an unchecked optimization; that any one false
conjunct cancels the conjunction; and that a composite monitor's deadline runs
from the sample completing it. `PulseFormal.Signals` covers the rest of one
sample: a step's trace is exactly the due monitors, an emission only follows a
reached deadline and happens at most once, starting and cancelling are mutually
exclusive so the documented cancel-before-create order is not load bearing, and
a `decide`-checked regression pins monitor creation to the state before the
immediate pass. The fold over immediate rules is not characterized, and no
theorem relates either module to the Python runtime.
`PulseFormal.Signals` is the executable counterpart one level up: it runs the
condition lifecycle directly on membership bits rather than on positions, which
is the level at which conjunctive guards are defined. The Lean and Python
kernels independently execute a 128-case two-signal grid varying the initial
bits, which member each of two samples touches and to what value, and whether
an immediate rule is present. Final state, live monitor count, and sustained
emissions agree exactly; the grid produces six distinct observable outcomes, so
the agreement is not vacuous. Its horizon deliberately stops before every timer
drains, or the monitor count would be constant. Per-zone instantaneous
crossings are a single-signal fact covered by the spatial grid below and are
not re-derived there.
The Lean and production Python executables independently run 32 combinations
of three membership bits, an immediate-rule switch, and a dual-rule switch. The
latter creates equal-deadline timers for two grounded subjects; declaration
rank, rather than lexical spelling, breaks the tie, and CI rejects any
state, pending-monitor, event-subject/kind, or event-time difference. No theorem yet refines the
general Python runtime, and computational geometry is abstracted behind a total membership function; see
[`formal/lean`](formal/lean/README.md).

A matched composition experiment retains the RDF/SHACL cold-chain inputs and
executes the temporal policy in the third-party Sismic 1.6.11 statechart
interpreter. The exact baseline outcome matches PULSE. Six single-site faults
then locate identifier, effect-domain, clock-adapter, scenario-isolation,
evidence-role, and monitor-start obligations across PULSE, an unprofiled
RDF+statechart composition, and a
profiled composition with explicit binding/invariant/adapter contracts. This is
contract-location evidence on one task, not a usability or language-superiority
study; see the
[`statechart comparison`](experiments/statechart-comparison/README.md).

A tenth experiment loads the complete since-1980 workload into a persistent
PostgreSQL 18/PostGIS 3.6 database. A GiST-indexed `ST_Covers` query returns
371,358 positive membership rows over 300,033 stored points. Replacing the
container while retaining its volume preserves every point and the index; the
derived membership, 4,800 instantaneous-event, and 12,831 sustained-event
layers have zero differences from PULSE across 1,476,290 transition-zone
pairs. See the [`PostGIS baseline`](experiments/postgis/README.md).

An eleventh evidence path maps every identifier in the normative GeoSPARQL 1.1
Abstract Test Suite: all seven class groups and all 55 abstract-test identifiers
are represented by 185 researcher-authored probes, including 96 query-rewrite
rule-shape assertions. The pinned unmodified Jena 6.1.0 baseline passes 112/185
probes, while the isolated PULSE Geometry and H3 profiles pass 185/185. These are
custom probe-coverage results, not conformance-class claims or an OGC-issued
certification; the finite-resolution H3 and local metric approximation
boundaries are reported explicitly. See the
[`GeoSPARQL 1.1 probe matrix`](experiments/ogc-geosparql-1.1/README.md).
The official `opengeospatial/ogc-geosparql` RDF registers are separately pinned
by tag, commit, and SHA-256. A reproducible source audit compares the
researcher-transcribed 55-name Annex A manifest with 58 independently counted
requirements-register resources and 52 service-description features. The audit
does not independently parse the specification HTML and does not misrepresent
the auxiliary graphs as an executable OGC ETS.

A twelfth experiment exercises a durable mixed PostGIS component workload: 60% point
membership, 20% GiST window scans, and 20% synchronous position updates plus
event appends. The database and pgbench load generator run in separate
containers; every measured run starts from the same rebuilt, checkpointed
50,000-device state. It bypasses the PULSE parser, role-aware runtime, and projection
path, so its throughput is not end-to-end PULSE throughput. A 32/64/96-client closed-loop resource sweep reaches
24,683.86 TPS at 96 clients with 17.402 ms p99 and zero failures; the database
uses 13.71 CPU cores on average while the generator uses 4.79. SIGKILL recovery
takes 2.348 s and passes row, version, index, and post-recovery workload checks.
Open-loop Poisson tests use scheduled-start latency, so p99 includes queueing.
Across 18,864,158 completed transactions, the conservative three-repeat,
60-second lower bound is 10,000 TPS (13.044 ms worst p99, 0.0576% maximum skip),
and 12,000 TPS is the first failed target under the 20 ms p99 and 0.1% skip
budget. The 43,898.03 TPS exploratory completion peak is not SLO capacity. See the
[`production-oriented concurrency protocol`](experiments/postgis/CONCURRENCY.md).

## Out-of-order feeds

The runtime refuses to move backwards because its determinism is defined over
an ordered sample sequence. Real GPS and IoT feeds deliver out of order, so
`pulse_spatial.streaming` separates arrival order from event order: a watermark
and a bounded buffer restore event order before anything reaches the runtime,
whose semantics are unchanged.

For a conflict-free stream whose reordering stays inside the declared lateness
bound, every arrival permutation produces the same released order, the same
events, and the same final configuration as feeding the samples in event order.
That is checked over all permutations of fixed spatial and numeric streams, not
asserted.

A sample below the watermark has missed its place and is handled by a declared
policy — raise, or drop and count — rather than by silently reordering settled
history. Two samples sharing subject, member, and instant are refused, because
their relative order is exactly what arrival order would decide. Recomputing
settled history to absorb a late sample is deliberately not supported: it would
make the trace a function of delivery. The buffer is in-memory and makes no
delivery, progress, or throughput claim.

## Restarts

The runtime holds enough state that losing it changes behaviour rather than
merely forgetting: a monitor nine minutes into a ten-minute deadline simply
never fires. `pulse_spatial.persistence` writes it out and reads it back.

A snapshot holds the configuration, not the program. Zones, rules, and signals
come from recompiling the source, so the model lives in one place rather than
two that can disagree. Restoring into a different model is refused, with the
mismatch named: a membership bit is interpreted against a zone's bounds, so
moving them changes what the bit means even though the zone keeps its name.

The property checked is that snapshotting, restoring, and continuing gives
exactly what continuing without the restart gives. Nothing is claimed about
surviving a crash mid-write, about two runtimes sharing a snapshot, or about
storage.

## Repository map

- `REPRODUCE.md` — top-level paper-to-command reproduction manifest

- `docs/formal-semantics.md` — core calculus, judgments, theorems, and proofs
- `docs/language-design.md` — semantic scope and research plan
- `docs/projections.md` — RDF projection contract and portability boundary
- `docs/reference-validation.md` — cross-view parity protocol and limitations
- `docs/standards-map.md` — standards alignment and non-equivalence boundaries
- `docs/evaluation-plan.md` — research questions, experiment matrix, and claims
- `experiments/ibtracs/` — real-data protocol, snapshot, and scale results
- `experiments/spatiotemporal/` — multizone duration protocol and results
- `experiments/geosparql-external/` — Apache Jena external-system agreement
- `experiments/ogc-geosparql-1.1/` — complete ATS inventory and class audit
- `experiments/formal-properties/` — bounded exhaustive semantic checks
- `experiments/lean-trace-bridge/` — finite Lean/Python observable-trace bridges,
  spatial and multi-signal
- `experiments/composition/` — three-path executable composition comparison
- `experiments/statechart-comparison/` — matched Sismic fault-location study
- `experiments/topology/` — Point/Polygon boundary differential corpus
- `experiments/end-to-end/` — real-track four-mode integration case
- `experiments/semantic-sensitivity/` — semantic policy mutation checks
- `experiments/postgis/` — persistence, concurrency, recovery, and SLO reports
- `external/jena-geosparql/` — pinned Java/Docker comparison harness
- `external/ogc-geosparql-1.1/` — integrity-pinned official auxiliary RDF registers
- `formal/lean/` — Lean 4 safety kernel and verified paper-subset compiler
- `grammar/pulse-s.ebnf` — PULSE surface syntax
- `src/pulse_spatial/` — language, compiler, geometry, runtime, streaming, and
  projections
- `examples/` — executable language examples
- `tests/` — executable semantic contracts

## Near-term roadmap

1. Extend the 32-case Python/Lean observable-trace correspondence to a generated
   well-typed surface corpus and prove rule-aware, declaration-ordered runtime
   refinement beyond the current bounded bridge.
2. Persist the stream reorder buffer alongside the runtime state, which is
   snapshotted already, so a restart resumes mid-stream rather than mid-window.
3. Add explicit accuracy regions and coordinate transformations.
4. Add polygon holes, multipolygons, and explicit antimeridian handling.
5. Project temporal events and intervals through an OWL-Time profile, and
   project derived events at all.
6. Submit the GeoSPARQL profiles to an independent implementation test and
   replace the local H3 metric approximation with geodesic operations.
7. Repeat the open-loop protocol on pinned bare-metal and cloud instances,
   then study connection pooling, partitioning, replicas, and failover.
8. Expand beyond the supported Point/simple-Polygon standards profile without
   weakening the explicit non-conformance boundary.

## License

Apache-2.0.
