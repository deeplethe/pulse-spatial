# PULSE spatiotemporal evaluation plan

The evaluation separates semantic correctness, empirical execution,
interoperability, modeling burden, and human usability. Passing one category
must not be reported as evidence for another.

## Research questions

- **RQ1 -- role confinement:** Can asserted, observed, normative, and
  hypothetical spatiotemporal content coexist without silent overwrites?
- **RQ2 -- spatial correctness:** Do PULSE Point/Polygon membership and
  crossing traces agree with an independent geometry engine?
- **RQ3 -- temporal correctness:** Do duration-qualified events agree with a
  separately implemented, researcher-authored event sweep under a frozen clock policy?
- **RQ4 -- projection fidelity:** Do RDF, GeoSPARQL, SOSA, SHACL, and OWL-Time
  views preserve their declared subset of the authoritative model?
- **RQ5 -- composition burden:** For the same executable workload, which
  identifiers, files, adapters, and duplicated rules are required by PULSE and
  by a GeoSPARQL + SHACL + workflow composition?
- **RQ6 -- usability:** Do modelers complete equivalent tasks more accurately
  or quickly? This requires a preregistered user study and cannot be inferred
  from lines of code.

## Experiment matrix

| ID | Evidence | Baseline | Status | Permitted claim |
|---|---|---|---|---|
| E0 | 88 semantic and integration tests | Explicit expected contracts | Executed | Core invariants, the paper listing, live scenario cloning, identifier rejection, and the finite Python/Lean bridge hold for tested cases |
| E1 | RDF/SHACL cross-view validation | pySHACL + GEOS functions | Executed | Tested projection outcomes agree |
| E2 | 223 IBTrACS tracks, one polygon | Shapely/GEOS `covers` | Executed | Single-zone event-label parity |
| E3 | Five zones; 6/12/24-hour events | GEOS + separately implemented, researcher-authored event sweep | Executed | Discrete multizone spatiotemporal parity |
| E4 | 89 boundary/numeric cases; 9 rejection cases; 86 CRS84 shared-workload cases | Shapely/GEOS | Executed | Differential parity for the frozen Point/simple-Polygon corpus |
| E5 | Frozen cold-chain implementation | GeoSPARQL/SHACL and MF-JSON Prism compositions | Executed | Outcome equivalence and descriptive composition only |
| E6 | Chronological frozen-rule holdout | Moving Features/workflow baseline | Planned | Limited temporal transfer |
| E7 | Counterbalanced modeling tasks | Qualified participants | Planned | Usability differences with uncertainty |
| E8 | 7,396 external query rows; four Simple Features relations | Apache Jena GeoSPARQL 6.1.0 | Executed | External-engine agreement for the supported profile |
| E9 | Transition kernel plus duration-monitor lifecycle | Lean 4.30.0 | Executed | Core safety plus cancellation, exact-deadline, future-deadline, and finite-growth properties are proof-checked |
| E10 | 300,033 persisted points; 1,476,290 transition-zone pairs | PostgreSQL 18/PostGIS 3.6 with GiST | Executed | Indexed membership and derived-event parity with restart persistence |
| E11 | 55/55 GeoSPARQL 1.1 Annex A identifiers; 185 custom probes; 96 query-rewrite rule shapes | Normative OGC 22-047r1 inventory + Jena 6.1.0 + H3 4.4.0 | Executed | Native baseline 112/185; isolated PULSE profiles 185/185 under a researcher-authored harness; no conformance-class claim |
| E12 | Separated-container concurrency, PostgreSQL/WAL/resource telemetry, SIGKILL recovery, open-loop SLO | PostgreSQL 18/PostGIS 3.6 + pgbench | Executed | Reset-state single-node scaling; 10k TPS host-scoped repeated-window lower bound; recovery evidence |
| E13 | Official RDF source integrity and inventory audit | OGC `ogc-geosparql` tag `1.1.0-ghpages` | Executed | 55 Annex allocations are source-corroborated; 55/58/52 inventory differences are explicit, not treated as an ETS |
| E14 | Same 7,396 Point/Polygon pairs and four predicates as E8 | PostgreSQL 18/PostGIS 3.6 | Executed | Zero-mismatch PULSE/Jena/PostGIS triangulation on one shared workload |
| E15 | Lean post-parse compiler subset plus canonical IR for the paper listing | Lean 4.30.0 exporter + Python compiler | Executed | Conditional/local compiler lemmas for the mechanized subset; exact cross-implementation IR equality for one executable model |
| E16 | Conjunctive guard algebra, joint clock frame property, and the whole of one sample: monitor creation, emission, within-sample ordering, immediate pass | Lean 4.30.0 over an abstract membership assignment | Executed | Conservativity of conditions over crossings, soundness of restricting re-evaluation to mentioning conditions, cancellation by any conjunct, exact composite deadline, emission only after a reached deadline and at most once, mutual exclusion of start and cancel, and the pre-immediate state seen by monitor creation; the immediate fold is not characterized and no Python-refinement claim is made |
| E17 | 128-case two-signal grid: final state, live monitor count, sustained emissions | Lean 4.30.0 `PulseFormal.Signals` executable kernel vs the production Python runtime | Executed | Exact observable agreement of the condition-driven lifecycle over the declared finite grid; not a refinement theorem and not a claim about instantaneous crossings |
| E18 | All arrival permutations of fixed spatial and numeric streams under a bounded reorder buffer | The same samples fed to the runtime directly in event order | Executed | Arrival-order independence for conflict-free streams reordered within the declared lateness; no delivery, progress, throughput, or durability claim |
| E21 | Snapshot, restore, and continue against continuing without a restart | The same stream run straight through | Executed | Round-trip equivalence of events and configuration for a model exercising a live monitor, a partly filled window, a crossing count, a running total, and a deadband bit; no durability, atomicity, or concurrent-writer claim |
| E20 | Windowed counts and time-weighted averages; frame property extended to time advance | Lean 4.30.0 over an abstract schedule of breakpoints | Executed | An advance touches only windowed members and changes nothing between breakpoints, so walking a finite schedule is sound; no claim that the schedule computed by the runtime is the right one, which rests on tests |
| E19 | 128-case derived-member grid: every sample is of an input while the rule reads only the member derived from it | Lean 4.30.0 `signalSampleTouched` vs the production Python runtime with a real `difference` | Executed | Exact observable agreement of the dependency-closure lifecycle over the declared finite grid; the Python bits come from values while the Lean kernel takes them as given, and it is not a refinement theorem |

## Current E3 protocol

The authoritative clock is discrete event time. Positions use sample-and-hold
between ordered observations. At a timestamp shared by a timer deadline and a
new move, the timer fires first. A crossing starts one monitor for each duration;
an inverse crossing cancels monitors that have not reached their deadline.

The comparison evaluates:

1. the Boolean membership label for every transition-zone pair;
2. every instantaneous `enters` or `leaves` label;
3. every sustained label including start, effective, and emission timestamps.

The report additionally summarizes emission lag and identifies monitors that
remain un-emitted by track end or an inverse crossing. It does not infer the
unobserved continuous path between samples.

All five polygons are experiment-defined, may overlap, and are not official
NOAA boundaries. The independent path uses Shapely/GEOS for membership and a
separately implemented event-sweep algorithm for duration deadlines.

## E5 composition protocol

E5 freezes one trajectory, boundary policy, timer ordering, duration, and state
transition. PULSE, a Semantic Web composition, and an MF-JSON Prism composition
must reproduce the complete expected trace. MF-JSON Prism uses `Step`
interpolation; MF-JSON Trajectory's linear interpolation would be a different
task. Non-PULSE paths use explicit workflow code because representation,
query, and validation standards do not themselves execute the state change.

Artifact file count, substantive lines, declared components, and warm-process
timing are recorded as descriptive facts about the checked-in implementations.
They are not treated as proxies for usability, maintainability, or productivity.

## E4 topology-corpus protocol

E4 is deliberately a differential regression corpus rather than an official
standards-conformance suite. It compares the complete `within`, `onBoundary`,
and `coveredBy` result tuple for every valid case and checks explicit rejection
contracts for invalid geometry and CRS use. The cases cover boundary edges and
vertices, concavity, ring orientation, near-boundary coordinates, very small
and thin polygons, and large-offset local grids. Holes and antimeridian cases
are excluded because the current language slice cannot represent them.

## Reporting rules

- Always publish source/snapshot hashes, environment versions, and raw JSON.
- Treat timing as a local microbenchmark unless a database benchmark is run.
- Report exact mismatch counts and samples, not only aggregate event counts.
- Do not call E2 or E3 GeoSPARQL conformance tests.
- Do not call E4 an OGC or GeoSPARQL conformance suite.
- Report E21 as round-trip equivalence only. The snapshot is a plain file
  written by the process itself: nothing is claimed about surviving a crash
  mid-write, about two runtimes sharing one snapshot, or about storage. What is
  checked is that restoring and continuing gives what continuing would have
  given, over a stream that leaves every kind of state behind -- which
  `test_the_prelude_really_leaves_state_behind` asserts so the equivalence
  cannot become vacuous.
- State E20's boundary precisely. What is proved is that an advance touching
  only windowed members changes nothing away from its breakpoints, so walking a
  finite schedule is sound. What is *not* proved is that the schedule the
  runtime computes contains every instant it should: that the crossing of a
  time-weighted average is solved correctly rests on tests, not on a theorem.
  The mechanization is about the shape of an advance, not about the arithmetic
  of a mean.
- Report E19 as a test of the dependency closure specifically: the rule never
  names the sampled member, so a runtime filtering on the named member alone
  would leave every case inert. State that the grid yields six distinct
  observable outcomes, and that the Lean side takes membership bits as given
  while the Python side computes them from values, so agreement covers the
  lifecycle rather than the arithmetic.
- Report E18 as arrival-order independence only, over the exhaustively checked
  permutations of the declared fixed streams. It says nothing about delivery,
  progress, throughput, or restart durability, and it does not claim that late
  samples are absorbed: they are refused by a declared policy. Never describe
  the reorder buffer as making the runtime tolerant of arbitrary lateness.
- Report E17 as finite observable agreement between two independent
  implementations, never as refinement. Its compared surface is final state,
  live monitor count, and sustained emissions; per-zone instantaneous crossings
  are E0's spatial grid and are not re-derived. State that the grid yields six
  distinct observable outcomes, so the agreement is not vacuous.
- Describe E16 as covering one sample over an abstract membership assignment:
  the condition algebra, monitor creation, emission, within-sample ordering,
  and the immediate pass. Two limits must be stated with it. The fold over
  immediate rules is not characterized, so precedence among several firing
  rules is fixed by the definition rather than proved. And no theorem relates
  the module to the Python runtime; that correspondence is E17's finite grid,
  which is agreement, not refinement. Report the ordering result honestly: the
  documented order is checked by a decidable regression, and
  `starts_cancels_exclusive` shows the cancel-before-create order is not load
  bearing rather than that it was needed.
- Do not describe E9 or E15 as a proof of floating-point geometry, the complete
  parser/compiler, state-domain preservation, or arbitrary Python-runtime
  refinement. E15 checks conditional/local Lean compiler lemmas and one
  Python/Lean canonical-IR fixture; declaration-ordered rule-aware runtime
  refinement remains future work.
- Keep E10's parity claim separate from E12's concurrency and SLO evidence.
- Report E12's 10,000 TPS value only with its scheduled-start 20 ms p99,
  100 ms pgbench admission threshold, 0.1% skip budget, three-repeat 60-second
  reset-state single-host protocol. Keep the 24,683.86 TPS closed-loop result
  and 43,898.03 TPS exploratory completion peak separate from SLO capacity.
- Describe E11 as 112/185 custom probes for the unmodified Jena baseline and
  185/185 for the isolated PULSE profiles, mapped to all 55 Annex A identifiers.
  Do not infer conformance-class passage from the researcher-authored probes.
  State the H3 finite-resolution and local metric approximation boundaries.
- Describe E13 as a provenance and cross-source consistency audit, never as
  execution of an official ETS. Annex A remains the normative authority.
- Describe E14 as shared-workload semantic agreement, not OGC certification or
  a like-for-like performance contest.
- Do not infer usability from syntax length or artifact count.
- Do not extrapolate sample-and-hold results to continuous trajectories.
