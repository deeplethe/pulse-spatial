# Drilling rule modeling study — candidate rules, unscreened

Status: **draft, awaiting domain screening.** No encoding attempted yet.

## Why this file exists

The paper's own limitation is that the first author implemented every
executable path. A modeling study written by the same person, over rules that
person chose, would reproduce that weakness at larger scale rather than address
it.

So the rules are collected before any encoding is attempted, from public
sources, in their source phrasing. Rules that look hard or impossible to encode
are kept deliberately — they are the point. The measured output of this study is
not a success rate but the list of things the language cannot say.

## Source caveat

These come from training material, review articles, and vendor and regulator
summaries, not from the primary standards. API RP 49 is paywalled and was not
read; its action levels below are as reported by secondary sources. Thresholds
in practice are operator-specific and well-specific. **Every number here needs
domain correction before the study runs**, and a rule whose threshold is wrong
is still useful for expressiveness, since expressiveness does not depend on the
constant.

---

## Preregistered predictions

Recorded **before** any encoding attempt, so that the study cannot be scored
against predictions adjusted after the fact.

Predicted from reading the implementation, in an earlier session:

- **P1** Derived signals — rate of change, smoothing, and windowed aggregates
  are unrepresentable. Every zone reads a raw member value.
- **P2** Cross-subject conditions — a guard binds one process parameter, so a
  condition spanning two objects cannot be written.
- **P3** Bitemporality — `observe` carries one timestamp, so a revised or
  corrected reading cannot be distinguished from a new one.

Predicted from a first read of the collected rules, before encoding:

- **P4** Signal-to-signal comparison — a zone is a fixed region of one signal's
  value space. `flow_out > flow_in` compares two live signals and is not a
  membership test against any fixed region. Not anticipated before collection.
- **P5** Zone bounds that vary with another signal — the ECD window is bounded
  by pore pressure and fracture gradient, both of which vary with depth. Zone
  bounds are constants. Not anticipated before collection.
- **P6** Operation-state scoping — many rules apply only while drilling, only
  while tripping, or only at connections. A state-domain zone can express the
  scope as a conjunct, so this is predicted to be **expressible**, and is listed
  to record a prediction that can be wrong in the useful direction.

---

## Candidates

`Ctx` is the operational context the source attaches to the rule. It is part of
the rule, not decoration: several rules are only meaningful inside one context.

### A. Kick detection, while drilling

| # | Rule as stated by the source | Ctx |
|---|---|---|
| A1 | "Drilling Break — increase in drilling penetration rate" | drilling |
| A2 | "Increased Torque & Drag" as an indirect indicator of overpressure | drilling |
| A3 | Pit level gain detected by pit level measuring instruments; conventional PVT systems detect kicks exceeding 10 barrels, advanced outflow meters 3–5 barrels | drilling |
| A4 | "Increased Return Mud Flow Rate — exceeds mud input rate" | drilling |
| A5 | "Well Flowing with Pumps Off — formation fluid entering without circulation" | pumps off |
| A6 | "Return Mud Temperature Change — sharp increase in transition zones" | drilling |
| A7 | "Decreased D-Exponent — values lower-than-expected in transition zones" | drilling |
| A8 | Increased gas levels: drilled gas, connection gas, trip gas, or background gas elevation | drilling / connection / trip |
| A9 | Increased cutting size and shape: "long and splintery with angular edges" versus normal "small cuttings with rounded edges" | drilling |
| A10 | Decreased shale density with depth in abnormal zones | drilling |

### B. Kick detection, while tripping

| # | Rule as stated by the source | Ctx |
|---|---|---|
| B1 | "Improper Hole Fill-Up — inadequate mud volume replacement during pipe withdrawal" | tripping out |
| B2 | Trip tank continuous measurement for reliable volume detection | tripping |
| B3 | Trip gas appearing during bottoms-up circulation after a round trip | after round trip |

### C. Stuck pipe

| # | Rule as stated by the source | Ctx |
|---|---|---|
| C1 | "A sudden increase in drag or erratic torque during string rotation" | rotating |
| C2 | Overpull at connections above the pipe's own weight, as "one of the most frequent precursors of a stuck pipe event" | at connections |
| C3 | Differential sticking: increase in torque and drag while drilling permeable or depleted zones, with circulation not interrupted | drilling, permeable zone |
| C4 | "Inability for reciprocating the drill string" | any |
| C5 | Overpulls on connections or after surveys with full circulation | at connections / after survey |

### D. H2S and gas safety

| # | Rule as stated by the source | Ctx |
|---|---|---|
| D1 | H2S concentration reaching ten ppm triggers audible and visible alarms locally and remotely | any |
| D2 | Action levels of 10 ppm H2S and 2 ppm SO2 | any |
| D3 | Three designated hazard condition levels: green, yellow, red | any |
| D4 | Continuous monitoring at mud logging unit, bell nipple/mud return trough, shale shaker, mud pit room, drill floor, and living-quarters air intake | any |

### E. Pressure window

| # | Rule as stated by the source | Ctx |
|---|---|---|
| E1 | ECD "should be greater than pore pressure, but below the fracture pressure necessary to fracture the formation being drilled" | circulating |
| E2 | ECD must remain inside the window between pore pressure and formation fracture gradient, which is narrow in critical formations | circulating |

---

---

## Annotation

Added after a second collection pass, before any encoding. Annotations are
sourced wherever a source states them; where none was found the cell says so
rather than carrying a guess. **`?` marks an annotation that needs domain
verification** — an unsourced cell is a question, not a finding.

`Agg` classifies what the rule aggregates, because that is what decides whether
PULSE can express it without a new mechanism:

- **none** — reads a current value; expressible today
- **rate** — change between consecutive samples; expressible today via `rate`
- **const** — count, max, min, or "did it ever" over a window; piecewise
  constant, so it can reuse the deadline mechanism without a tick
- **linear** — average or integral over a window; piecewise linear, so a
  crossing has to be solved for. Outside the current design.

`Win` is the window: none, count-based (last N samples), or time-based.

| # | Duration | Agg | Win | Source for the annotation |
|---|---|---|---|---|
| A1 | ? | rate | none | Rate is inherent in "penetration rate"; no duration found |
| A2 | ? | rate | ? | "Increased" implies a trend; no threshold or window found |
| A3 | ? | none | none | Threshold sourced (10 bbl conventional, 3–5 bbl advanced); duration not |
| A4 | ? | none | none | Comparison of two live signals; no duration found |
| A5 | **5 min** | none | none | "Pumps off for 5 minutes, watch for wellbore flow" |
| A6 | ? | rate | ? | "Sharp increase" implies a rate; unquantified |
| A7 | ? | none | none | D-exponent is computed per interval, not windowed |
| A8 | ? | none | none | Connection and trip gas are per-event readings |
| A9 | — | — | — | Cuttings shape is not a sampled signal; outside any runtime |
| A10 | ? | rate | ? | "with depth" is a trend against depth, not time |
| B1 | ? | const | time | Fill volume against expected displacement; accumulates |
| B2 | ? | const | time | Trip tank totalises |
| B3 | ? | none | none | Per-event reading during bottoms-up |
| C1 | ? | rate | ? | "Sudden increase"; "erratic" implies variance, unquantified |
| C2 | ? | none | none | Overpull is a difference from expected string weight |
| C3 | ? | none | none | Cross-object; no duration found |
| C4 | ? | none | none | Absence of motion |
| C5 | ? | none | none | Scoped to connections and post-survey |
| D1 | none | none | none | Alarm "when the concentration reaches ten ppm" — instantaneous |
| D2 | none | none | none | Action levels are concentrations, not exposures |
| D3 | none | none | none | Three hazard bands are concentration bands |
| D4 | — | — | — | A siting requirement, not an executable rule |
| E1 | ? | none | none | Instantaneous comparison against two varying bounds |
| E2 | ? | none | none | As E1 |

### Rules added by the second pass

Occupational exposure limits were missing from the first collection, and they
are the most standard rule shape in industrial safety.

| # | Rule as stated by the source | Ctx | Duration | Agg | Win |
|---|---|---|---|---|---|
| D5 | ACGIH TLV for H2S: 1 ppm as an 8-hour time-weighted average | any | — | **linear** | time, 8 h |
| D6 | ACGIH STEL for H2S: 5 ppm, "the maximum concentration workers can be exposed to for 15 minutes" | any | — | **linear** | time, 15 min |
| D7 | OSHA PEL for H2S: 20 ppm as an 8-hour time-weighted average | any | — | **linear** | time, 8 h |
| A11 | A flow check is at least 15 minutes, typically 10–15 and up to 30 depending on mud type and formation permeability | on a warning sign | 10–15 min | none | none |
| A12 | On a positive kick indicator the well is shut in immediately, without a flow check | on a positive indicator | none | none | none |

A11 and A12 together are a distinction the domain draws and PULSE already has:
a warning sign starts a timed check, a positive indicator acts at once. That is
the difference between a duration-qualified rule and an immediate one.

### What the annotation changes

Three findings, and the third reverses a decision.

1. **Most rules need no aggregate.** Fourteen of the first collection read a
   current value or a rate, both expressible today.
2. **Two are not signals at all.** A9 (cuttings shape) and D4 (sensor siting)
   are outside any sampled-signal runtime, and should be recorded as such rather
   than counted as expressiveness failures.
3. **Time-weighted averages are the standard form of an exposure limit, and
   they are the case the design excludes.** `docs/derived-signals-design.md`
   sequenced piecewise-constant aggregates first and deferred averages, on the
   reasoning that counts avoid an arbitrary tick. The collected rules do not
   support that order: no count-based rule was found in public material, while
   TWA and STEL appear in every occupational limit. The searched evidence says
   averages matter more than counts, which is the opposite of the plan.

That reordering is exactly what a rule collection is for, and it is not a
conclusion this study is entitled to draw from three web searches. **It needs
verification before it moves the roadmap.**

### Sources for the annotation

- Flow check duration and the warning-sign/positive-indicator split:
  <https://www.drillingmanual.com/flow-check-definition-procedure/>,
  <https://www.rigworker.com/procedures/flow-checks.html>,
  <https://learn-well-control.com/how-to-react-to-a-warning-sign/>
- H2S exposure limits: <https://www.osha.gov/hydrogen-sulfide/standards>,
  <https://www.safeopedia.com/definition/678/h2s-exposure-limits>,
  <https://www.cdc.gov/niosh/chemicals/pel88/pell-pages/7783-06.html>
- Pit gain detection thresholds:
  <https://www.bsee.gov/sites/bsee.gov/files/research-reports/5023aa.pdf>

A search for count-based rules — "N consecutive increases", "N events in a
shift" — returned no usable material. That absence is recorded because it is
what reorders the roadmap, and an absence found by three searches is weak
evidence either way.

---

## What screening needs from you

1. **Correct or delete wrong rules.** Anything that misstates practice should go
   or be fixed; a plausible-sounding wrong rule is worse than no rule.
2. **Add what is missing.** The collected set is biased towards well control and
   stuck pipe because those dominate public training material. Rules you have
   actually seen fire — from daily reports, incident reviews, or an operator's
   own alarm configuration — are worth more than anything here.
3. **Fill the `?` durations.** Sources rarely state one, practice usually does,
   and the duration is where PULSE's contract is most specific. Every `?` in the
   annotation table is a question for you.
4. **Confirm or refute the count-versus-average finding.** The annotation claims
   time-weighted averages matter and counts do not, on the strength of three
   searches and one absence. If you have seen count-based rules in practice —
   "three excursions in a shift", "N consecutive increases" — that claim is
   wrong and the roadmap should not move.
5. **Do not remove rules for being hard to encode.** That is the study.

## Protocol once screened

For each rule, record one of: encoded cleanly; encoded with a workaround, with
the workaround written down; or not expressible, with the missing capability
named. Then execute the encodable ones against real or synthetic series and
check the behaviour against domain expectation. The three-way split is the
result, and the third column is the contribution.
