/-
Emit the derived-member observable-trace grid.

The rule's condition names only the derived member, while every sample is of its
input.  A runtime that filtered on the named member alone would skip every
sample and emit nothing, so this grid is exactly a test of the dependency
closure: the sample touches the input and the member computed from it together.

Each case fixes the membership bits of the input and the derived member at the
start and at two samples.  The Python side realizes those bits with a real
difference over real values; see `signal_trace_bridge`'s sibling module.
-/

import PulseFormal.Signals

open PulseFormal

private def input : Id := 0
private def derivedMember : Id := 1
private def inputZone : Id := 10
private def derivedZone : Id := 11
private def subject : Id := 0

/-- Reads the derived member only.  The input never appears. -/
private def breachCondition : Condition :=
  [ { member := derivedMember, zone := derivedZone, negated := true } ]

private def durationRule : ConditionRule :=
  { name := 0
    subject := subject
    region := derivedZone
    condition := breachCondition
    fromState := 0
    toState := 2
    duration := 2 }

private def immediateRule : ConditionRule :=
  { name := 1
    subject := subject
    region := derivedZone
    condition := breachCondition
    fromState := 0
    toState := 1
    duration := 0 }

private def env (withImmediate : Bool) : SignalEnv :=
  { durationRules := [durationRule]
    immediateRules := if withImmediate then [immediateRule] else [] }

private def bitsOf (inputInside derivedInside : Bool) : Id → Id → Bool :=
  fun member zone =>
    if member = input && zone = inputZone then inputInside
    else if member = derivedMember && zone = derivedZone then derivedInside
    else false

private def assignmentOf (inputInside derivedInside : Bool) : Assignment :=
  bitsOf inputInside derivedInside

/-- A sample always touches both, because the derived member is refreshed with
its input. -/
private def touched : List Id := [input, derivedMember]

structure DerivedCaseSpec where
  initialInput : Bool
  initialDerived : Bool
  firstInput : Bool
  firstDerived : Bool
  secondInput : Bool
  secondDerived : Bool
  immediate : Bool

private def booleans : List Bool := [false, true]

private def derivedCases : List DerivedCaseSpec :=
  booleans.flatMap fun initialInput =>
    booleans.flatMap fun initialDerived =>
      booleans.flatMap fun firstInput =>
        booleans.flatMap fun firstDerived =>
          booleans.flatMap fun secondInput =>
            booleans.flatMap fun secondDerived =>
              booleans.map fun immediate =>
                { initialInput, initialDerived, firstInput, firstDerived,
                  secondInput, secondDerived, immediate }

private def initialConfig (spec : DerivedCaseSpec) : SignalConfig :=
  { assignment := assignmentOf spec.initialInput spec.initialDerived
    states := fun _ => 0
    pending := []
    clock := 0 }

private def runCase (spec : DerivedCaseSpec) : SignalOutcome :=
  match
    signalSampleTouched (env spec.immediate) (initialConfig spec) touched
      (bitsOf spec.firstInput spec.firstDerived) 1 with
  | .error source => .error source
  | .ok afterFirst firstTrace =>
      match
        signalSampleTouched (env spec.immediate) afterFirst touched
          (bitsOf spec.secondInput spec.secondDerived) 2 with
      | .error source => .error source
      | .ok afterSecond secondTrace =>
          match signalAdvance (env spec.immediate) afterSecond 3 with
          | .error source => .error source
          | .ok final advanceTrace =>
              .ok final (firstTrace ++ secondTrace ++ advanceTrace)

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

private def renderCase (spec : DerivedCaseSpec) : String :=
  let header :=
    "{\"initialInput\":" ++ boolText spec.initialInput ++
    ",\"initialDerived\":" ++ boolText spec.initialDerived ++
    ",\"firstInput\":" ++ boolText spec.firstInput ++
    ",\"firstDerived\":" ++ boolText spec.firstDerived ++
    ",\"secondInput\":" ++ boolText spec.secondInput ++
    ",\"secondDerived\":" ++ boolText spec.secondDerived ++
    ",\"immediate\":" ++ boolText spec.immediate
  match runCase spec with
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
    toString derivedCases.length ++ ",\"cases\":[" ++
    String.intercalate "," (derivedCases.map renderCase) ++ "]}\n"
