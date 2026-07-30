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

## What screening needs from you

1. **Correct or delete wrong rules.** Anything that misstates practice should go
   or be fixed; a plausible-sounding wrong rule is worse than no rule.
2. **Add what is missing.** The collected set is biased towards well control and
   stuck pipe because those dominate public training material. Rules you have
   actually seen fire — from daily reports, incident reviews, or an operator's
   own alarm configuration — are worth more than anything here.
3. **Mark which ones carry a real duration.** Sources rarely state one, but
   practice usually does ("sustained for N minutes"), and the duration is where
   PULSE's contract is most specific.
4. **Do not remove rules for being hard to encode.** That is the study.

## Protocol once screened

For each rule, record one of: encoded cleanly; encoded with a workaround, with
the workaround written down; or not expressible, with the missing capability
named. Then execute the encodable ones against real or synthetic series and
check the behaviour against domain expectation. The three-way split is the
result, and the third column is the contribution.
