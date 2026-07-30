# Encoding attempt: what the language can and cannot say

Status: **expressiveness result only.** Not a validity result, and the
difference matters — see the caveat before reading the table.

## What this is and is not

The rules in `CANDIDATES.md` were collected from public sources before any
encoding was attempted, which is the part of the protocol that guards against
choosing rules the language happens to fit. The durations were not in those
sources, and are filled in here rather than by a domain expert.

So the three-column result below says whether a rule **can be written**, and
nothing about whether it is the **right rule**. Expressiveness does not depend on
the constant: "torque rate above X sustained Y minutes" is writable or not
whatever X and Y are. Everything about thresholds, durations, and whether these
are the rules a rig would actually run remains unverified.

Concretely: this cannot be reported as "PULSE expresses N of M real drilling
rules". It can be reported as "over a collected rule set, these capabilities
were needed and these were missing".

## Durations, and why most were not available

Public material states almost none of them. Drilling alarm setpoints are
configured per operator, per well, and per crew, so the constants live in rig
configuration rather than in standards. Alarm systems are described generically
in terms of a setpoint, a hysteresis, and an on-delay measured in seconds,
without values.

| Provenance | Meaning |
|---|---|
| **sourced** | A public source states it |
| **inferred** | Filled here to permit encoding; unverified |
| **config** | Operator-specific by nature; no public value exists to find |

| # | Duration | Provenance |
|---|---|---|
| A5 | 5 min | sourced — "pumps off for 5 minutes, watch for wellbore flow" |
| A11 | 10–15 min | sourced — flow checks "at least 15 minutes", 10–15 typical |
| A12 | none | sourced — a positive indicator is shut in at once |
| D5 | 8 h | sourced — ACGIH TLV averaging period |
| D6 | 15 min | sourced — STEL averaging period |
| D7 | 8 h | sourced — OSHA PEL averaging period |
| F1 | 1 min | sourced — ISA-18.2 chattering example |
| F2 | 10 min | sourced — chattering over a 10-minute window |
| F3 | 10 min | sourced — ISA-18.2 alarm rate interval |
| G1 | 1 h | sourced — "a moving one hour period" |
| A1–A3, A6–A8, A10 | 1–5 min | config |
| B1–B3, C1–C5 | 5–15 min | config |
| D1–D3, E1–E2 | none | config — concentration and pressure bands are instantaneous |

## Result

`clean` — writable directly. `workaround` — writable only by restating it, with
the restatement recorded. `missing` — not writable; the capability is named.
`out of scope` — not a sampled signal at all, so not an expressiveness failure.

| # | Verdict | Encoding, or what is missing |
|---|---|---|
| A1 | clean | `rate(depth)` against a zone |
| A2 | clean | `rate(torque)` against a zone |
| A3 | clean | numeric zone on pit volume |
| A4 | clean | `difference(flow_out, flow_in)` against a zone |
| A5 | clean | conjunction of flow and the pump's state, across a relation |
| A6 | clean | `rate(temperature)` |
| A7 | workaround | the d-exponent is a formula over ROP, WOB, RPM and bit size; only `difference` and `rate` exist, so it must be computed upstream and fed in as a member — a Tier 3 concession, which moves a contract site out of the model |
| A8 | clean | numeric zone on gas reading |
| A9 | out of scope | cuttings size and shape are not a sampled signal |
| A10 | **missing** | shale density "with depth" is a derivative with respect to another signal; `rate` is per second only |
| B1 | **missing** | hole fill-up compares accumulated volume against expected displacement, which needs an integral |
| B2 | **missing** | trip tank totalising, as B1 |
| B3 | clean | numeric zone on trip gas |
| C1 | workaround | "sudden increase" is `rate(drag)`; "erratic torque" is variance over a window, which does not exist, so only half the rule is written |
| C2 | clean | `difference(hookload, expected_weight)` |
| C3 | clean | conjunction across the relation to the pump — `examples/stuck_pipe.pulse` |
| C4 | workaround | "unable to reciprocate" becomes "rate near zero"; the modelling choice is not neutral, since inability and stillness differ |
| C5 | clean | conjunction with an operation-state zone |
| D1 | clean | numeric zone on concentration |
| D2 | clean | as D1 |
| D3 | clean | three zones over one member |
| D4 | out of scope | sensor siting is a requirement on the installation |
| D5 | clean | `average(h2s, over 8 h)` |
| D6 | clean | `average(h2s, over 15 min)` |
| D7 | clean | as D5 |
| E1 | clean | two margins — `examples/well_influx.pulse` |
| E2 | clean | as E1 |
| A11 | clean | duration-qualified rule |
| A12 | clean | immediate rule |
| F1 | workaround | a chattering alarm counts transitions **both ways**; `count` counts one direction, so it takes two counts and a sum, and no sum exists — in practice one direction is counted and the threshold halved, which is not the same rule |
| F2 | workaround | as F1 |
| F3 | clean | `count(enters(...), over 10 min)` |
| G1 | clean | `count(enters(drive, RunningZone), over 1 h)` |
| G2 | clean | as G1 |

**19 clean, 5 workaround, 3 missing, 2 out of scope**, as first attempted.

Four of the five missing capabilities have since been built, which changes what
several rows would now say: A10 becomes clean via `ratio`, and B1 and B2 become
clean via `total`. The table above is left as first written, because the value
of a collection like this is the record of what was missing when the rules were
first met, not a running scoreboard. C1 remains a workaround, since variance is
still absent.

## Capabilities the attempt found missing

Four, of which two were not predicted and one was designed but never built.

1. **Derivative with respect to another signal.** `rate` divides by elapsed
   time. A10 needs change per metre of depth.

   **Since implemented, and it needed no machinery at all.** Two rates divide
   by the same elapsed time and it cancels, so change per metre is
   `ratio(rate(density), rate(depth))` and only division had to be added. The
   gap was in the function set, not in the design.
2. **Integral or accumulator.** B1 and B2 compare accumulated volume against
   expected displacement. `docs/derived-signals-design.md` set integrals aside
   with averages; averages were then implemented and integrals were not.

   **Since implemented** as `total(x)`, and it turned out simpler than a
   windowed aggregate rather than harder: an accumulation never forgets, so no
   history is retained, only a running figure and the instant it was last
   brought up to date. Between samples the held value is constant, so the total
   is a straight line and a threshold crossing is one division.
3. **Variance over a window.** C1's "erratic torque". Still missing, and the
   only one of the five that is. `Var = avg(x squared) - avg(x) squared` is
   computable once a product exists, but `avg(x) squared` is quadratic in time,
   so its threshold crossing needs a quadratic root where the runtime solves
   only linear ones. Building it would mean either adding that, or detecting
   such crossings at breakpoints alone -- which would be a silent approximation
   of exactly the kind this design refuses elsewhere. Left undone rather than
   done approximately.

   A partial answer exists today: `difference(max(x, over W), min(x, over W))`
   gives the swing, which is how alarm configuration usually states the same
   concern.
4. **Windowed max and min.** Not in the table above because no collected rule
   states it plainly, but alarm configuration commonly compares maximum against
   minimum torque over an interval. These are piecewise constant, so the design
   already covers them and only `count` was built.

And one that is not an aggregate at all:

5. **Deadband, and the asymmetry between entering and leaving a zone.** A zone
   has one boundary, so a value sitting on it produces a crossing on every
   sample. Alarm practice sets a deadband precisely to stop that, and ISA-18.2
   treats chattering as the defect it prevents. PULSE's duration-qualified rule
   suppresses a *short* excursion but not a value oscillating around a
   threshold for a long time. This was not predicted, and it is the one that
   would show up first in a deployment.

   **Since implemented** — `range [2, 8] deadband 0.5`. Writing the test made
   the cost concrete and worse than expected: without a deadband, a reading
   oscillating on the limit does not merely produce noise, it *cancels the
   monitor on every return*, so a genuinely sustained excursion never
   accumulates its ten minutes and the alarm is never raised. The failure mode
   is a missed alarm, not a repeated one. `tests/test_deadband.py` holds both
   halves of that comparison.

## What the workarounds cost

Three of the five leave the model:

- A7 pushes the d-exponent formula into the pipeline;
- F1 and F2 change the rule rather than express it, counting one direction and
  halving the threshold, which is only equal if crossings alternate perfectly.

That last one is worth stating plainly, because a halved threshold looks like a
faithful encoding and is not.

## What this does not establish

No claim about usability, about whether these are the rules a rig runs, or about
the thresholds. The three-column split is over a researcher-collected set, with
researcher-filled durations, encoded by the same researcher — the exact
combination the paper's own limitations section warns about. It is useful for
deciding what to build next, and for nothing else until a domain reviewer has
been over it.
