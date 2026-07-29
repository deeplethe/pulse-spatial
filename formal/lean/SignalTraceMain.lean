/-
Emit the multi-signal observable-trace grid.

Two members carry one zone each, and one duration rule requires both to be
outside their zone.  Every case varies the initial bits, which member each of
two samples touches and to what value, and whether an immediate rule is present.
The Python runtime replays the same grid, and the bridge rejects any difference
in final state, pending count, or emitted sustained events.
-/

import PulseFormal.Signals

open PulseFormal

private def memberA : Id := 0
private def memberB : Id := 1
private def zoneA : Id := 10
private def zoneB : Id := 11
private def subject : Id := 0

/-- Both members must be outside their zone for the condition to hold. -/
private def breachCondition : Condition :=
  [ { member := memberA, zone := zoneA, negated := true },
    { member := memberB, zone := zoneB, negated := true } ]

private def durationRule : ConditionRule :=
  { name := 0
    subject := subject
    region := zoneA
    condition := breachCondition
    fromState := 0
    toState := 2
    duration := 2 }

private def immediateRule : ConditionRule :=
  { name := 1
    subject := subject
    region := zoneA
    condition := breachCondition
    fromState := 0
    toState := 1
    duration := 0 }

private def env (withImmediate : Bool) : SignalEnv :=
  { durationRules := [durationRule]
    immediateRules := if withImmediate then [immediateRule] else [] }

private def assignmentOf (insideA insideB : Bool) : Assignment :=
  fun member zone =>
    if member = memberA && zone = zoneA then insideA
    else if member = memberB && zone = zoneB then insideB
    else false

private def bitsFor (member : Id) (inside : Bool) : Id → Bool :=
  fun zone =>
    if member = memberA && zone = zoneA then inside
    else if member = memberB && zone = zoneB then inside
    else false

structure SignalCaseSpec where
  initialA : Bool
  initialB : Bool
  firstMemberIsB : Bool
  firstInside : Bool
  secondMemberIsB : Bool
  secondInside : Bool
  immediate : Bool

private def booleans : List Bool := [false, true]

private def signalCases : List SignalCaseSpec :=
  booleans.flatMap fun initialA =>
    booleans.flatMap fun initialB =>
      booleans.flatMap fun firstMemberIsB =>
        booleans.flatMap fun firstInside =>
          booleans.flatMap fun secondMemberIsB =>
            booleans.flatMap fun secondInside =>
              booleans.map fun immediate =>
                { initialA, initialB, firstMemberIsB, firstInside,
                  secondMemberIsB, secondInside, immediate }

private def initialConfig (spec : SignalCaseSpec) : SignalConfig :=
  { assignment := assignmentOf spec.initialA spec.initialB
    states := fun _ => 0
    pending := []
    clock := 0 }

private def actions (spec : SignalCaseSpec) : List SignalAction :=
  let firstMember := if spec.firstMemberIsB then memberB else memberA
  let secondMember := if spec.secondMemberIsB then memberB else memberA
  -- The horizon stops at 3 on purpose: a monitor started by the first sample
  -- has deadline 3 and fires, while one started by the second has deadline 4
  -- and is still live at the end.  Draining everything would make the pending
  -- count constant and stop it discriminating between cases.
  [ .sample firstMember (bitsFor firstMember spec.firstInside) 1,
    .sample secondMember (bitsFor secondMember spec.secondInside) 2,
    .advance 3 ]

private def boolText (value : Bool) : String :=
  if value then "true" else "false"

private def renderKind : EventKind → String
  | .enters => "\"enters\""
  | .leaves => "\"leaves\""
  | .sustained => "\"sustained\""

private def renderEvent (event : Event) : String :=
  "{\"kind\":" ++ renderKind event.kind ++
  ",\"subject\":" ++ toString event.subject ++
  ",\"region\":" ++ toString event.region ++
  ",\"effectiveAt\":" ++ toString event.effectiveAt ++
  ",\"emittedAt\":" ++ toString event.emittedAt ++ "}"

private def renderEvents (events : List Event) : String :=
  "[" ++ String.intercalate "," (events.map renderEvent) ++ "]"

private def renderCase (spec : SignalCaseSpec) : String :=
  let header :=
    "{\"initialA\":" ++ boolText spec.initialA ++
    ",\"initialB\":" ++ boolText spec.initialB ++
    ",\"firstMemberIsB\":" ++ boolText spec.firstMemberIsB ++
    ",\"firstInside\":" ++ boolText spec.firstInside ++
    ",\"secondMemberIsB\":" ++ boolText spec.secondMemberIsB ++
    ",\"secondInside\":" ++ boolText spec.secondInside ++
    ",\"immediate\":" ++ boolText spec.immediate
  match signalRun (env spec.immediate) (initialConfig spec) (actions spec) with
  | .error source =>
      header ++ ",\"status\":\"error\",\"finalState\":" ++
        toString (source.states subject) ++
        ",\"pending\":" ++ toString source.pending.length ++
        ",\"trace\":[]}"
  | .ok final trace =>
      header ++ ",\"status\":\"ok\",\"finalState\":" ++
        toString (final.states subject) ++
        ",\"pending\":" ++ toString final.pending.length ++
        ",\"trace\":" ++ renderEvents trace ++ "}"

def main : IO Unit :=
  IO.print <| "{\"schemaVersion\":1,\"caseCount\":" ++
    toString signalCases.length ++ ",\"cases\":[" ++
    String.intercalate "," (signalCases.map renderCase) ++ "]}\n"
